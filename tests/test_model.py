"""Deterministic model tests; run without a Home Assistant installation."""
import importlib.util
import sys
import types
import unittest
from datetime import datetime, UTC, timedelta
import json
from pathlib import Path

PKG = "custom_components.georgia_solar_forecast"
if importlib.util.find_spec("homeassistant") is None:
    module = types.ModuleType(PKG)
    module.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/georgia_solar_forecast")]
    sys.modules[PKG] = module

from custom_components.georgia_solar_forecast.model import (
    TZ, HOUR, Plane, Weather, Radiation, parse_amindi, parse_open_meteo,
    build_forecast, correction, plane_wh, learning_factor, cloud_proxy
)
from custom_components.georgia_solar_forecast.calibration import Calibrator

T0 = datetime(2027, 1, 1, tzinfo=TZ).astimezone(UTC)
P1 = Plane(2000, 37, 180)
P2 = Plane(1000, 30, 90)
OFF = Plane(0, 0, 0)

def data(n=168, gti=500, cloud=40):
    return {T0+i*HOUR: Radiation(gti, 20, cloud) for i in range(n)}

def forecast(d1=None, d2=None, weather=None, p2=OFF, factor=1):
    return build_forecast(P1, p2, d1 if d1 is not None else data(),
                          d2 or {}, weather or {}, T0, .85, .25, factor)

class ModelTest(unittest.TestCase):
    def test_api_azimuth(self):
        self.assertEqual([Plane(1,20,a).api_azimuth for a in (0,90,180,270,360)], [-180,-90,0,90,180])
    def test_open_meteo_preceding_hour(self):
        payload={"hourly":{"time":[int((T0+HOUR).timestamp())],
            "global_tilted_irradiance":[500],"temperature_2m":[20],"cloud_cover":[30]}}
        self.assertEqual(parse_open_meteo(payload)[T0], Radiation(500,20,30))
    def test_missing_is_not_zero(self):
        payload={"hourly":{"time":[int(T0.timestamp()),int((T0+HOUR).timestamp())],
            "global_tilted_irradiance":[None,500],"temperature_2m":[20,20],"cloud_cover":[30,None]}}
        parsed=parse_open_meteo(payload)
        self.assertNotIn(T0-HOUR,parsed)
        self.assertEqual(parsed[T0].cloud,None)
    def test_malformed_api(self):
        with self.assertRaises(ValueError): parse_open_meteo({"hourly":{"time":[1]}})
    def test_parse_amindi_dates_and_unknown(self):
        payload={"days":[{"date":"2027-01-01","hours":[
            {"hour":"00:00","title":"მოწმენდილი","t":"5°"},
            {"hour":"01:00","title":"უცნობი","t":"-2°"}]},
            {"date":"2027-01-02","hours":[{"hour":"00:00","title":"ღრუბლიანი","t":"8°"}]}]}
        parsed=parse_amindi('<script type="application/json" data-hx-data>'+json.dumps(payload)+'</script>')
        self.assertEqual(parsed[T0], Weather("მოწმენდილი",5,5))
        self.assertEqual(parsed[T0+HOUR].cloud_proxy,None)
        self.assertIn(T0+24*HOUR,parsed)
    def test_amindi_no_payload(self):
        with self.assertRaises(ValueError): parse_amindi("<html>not data</html>")
    def test_hybrid_bounded_and_fallback(self):
        sunny=Weather("მზიანი",20,5)
        cloudy=Weather("ღრუბლიანი",20,95)
        self.assertAlmostEqual(correction(sunny,100,.25),1.0875)
        self.assertAlmostEqual(correction(cloudy,0,.25),.9125)
        self.assertEqual(correction(None,50,.25),1)
        self.assertEqual(correction(sunny,50,0),1)
    def test_mixed_rain_unknown(self):
        self.assertIsNone(cloud_proxy("უმეტესად მზიანი, ნაწილობრივ წვიმა"))
    def test_no_irradiance_no_generation(self):
        self.assertEqual(plane_wh(P1,Radiation(0,10,100),.85),0)
        f=forecast(data(gti=0),weather={T0:Weather("მზიანი",20,0)})
        self.assertEqual(f.hours[0].wh,0)
    def test_warm_panels_decrease_output(self):
        self.assertGreater(plane_wh(P1,Radiation(700,0,0),.85),plane_wh(P1,Radiation(700,40,0),.85))
    def test_two_planes_and_local_day(self):
        f=forecast(data(),data(gti=200),p2=P2)
        self.assertEqual(len(f.hours),168)
        self.assertAlmostEqual(f.hours[0].wh,f.hours[0].mppt1+f.hours[0].mppt2)
        self.assertAlmostEqual(f.total(T0.astimezone(TZ).date()),sum(h.wh for h in f.hours[:24]))
    def test_gap_not_reported_as_complete(self):
        d2=data(); del d2[T0+HOUR]
        f=forecast(data(),d2,p2=P2)
        self.assertIsNone(f.total(T0.astimezone(TZ).date()))
        self.assertIsNone(f.remaining(T0))
        self.assertIsNone(f.at(T0+HOUR))
    def test_remaining_partial_current_hour(self):
        f=forecast()
        self.assertAlmostEqual(f.remaining(T0+timedelta(minutes=30)),f.hours[0].wh*23.5)
    def test_calibration_applies_only_to_hybrid(self):
        a=forecast(); b=forecast(factor=1.2)
        self.assertAlmostEqual(b.hours[0].wh,a.hours[0].wh*1.2)
        self.assertEqual(a.hours[0].raw_wh,b.hours[0].raw_wh)
    def test_calibration_minimum_and_bounds(self):
        self.assertEqual(learning_factor([1.2]*4),1)
        self.assertEqual(learning_factor([1.5]*5),1.3)
    def test_calibration_accepts_full_valid_hour(self):
        f=forecast()
        c=Calibrator()
        for m in range(61):
            c.sample(T0+timedelta(minutes=m),f.hours[0].hybrid_wh*1.1,True,f)
        self.assertEqual(len(c.ratios),1)
        self.assertAlmostEqual(c.ratios[0],1.1)
    def test_calibration_excludes_curtailment(self):
        f=forecast()
        c=Calibrator()
        for m in range(61):
            c.sample(T0+timedelta(minutes=m),f.hours[0].hybrid_wh, m!=30,f)
        self.assertEqual(c.ratios,[])
    def test_calibration_excludes_gaps(self):
        f=forecast()
        c=Calibrator()
        for m in list(range(20))+list(range(28,61)):
            c.sample(T0+timedelta(minutes=m),f.hours[0].hybrid_wh,True,f)
        self.assertEqual(c.ratios,[])
    def test_calibration_excludes_low_light(self):
        f=forecast(data(gti=50))
        c=Calibrator()
        for m in range(61):
            c.sample(T0+timedelta(minutes=m),f.hours[0].hybrid_wh,True,f)
        self.assertEqual(c.ratios,[])

if __name__ == "__main__":
    unittest.main()
