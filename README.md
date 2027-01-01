# Georgia Solar Forecast

**Experimental v0.1.0 — Home Assistant custom integration**, by Davit Basiladze.

Solar energy forecasts for Georgian cities, combining [Open-Meteo](https://open-meteo.com/) plane-of-array solar radiation and publicly displayed hourly weather conditions from [Amindi.org](https://amindi.org/). This is an independent project, not affiliated with either service. It does not change an inverter, battery, automation, or existing dashboard.

## Installation

1. In Home Assistant Marketplace, choose **Add from link**, enter `https://github.com/DavitBasiladze/georgia-solar-forecast`, and choose Integration if prompted. On HACS, use **Custom repositories → Integration** instead.
2. Install Georgia Solar Forecast, restart Home Assistant, then go to **Settings → Devices & services → Add integration** and search for **Georgia Solar Forecast**.
3. Select your Georgian city and enter the actual installed panel watts on each MPPT (sum of the **panel nameplate Wp**, not inverter AC output rating).
4. Enter tilt and compass azimuth for each plane. North 0°, east 90°, south 180°, west 270°. MPPT 2 Wp = 0 disables the second plane. Default 2,000 Wp, 37°, 180° are **examples**, not detected hardware.
5. Set system efficiency; 85% is an initial modelling assumption, not a measured inverter efficiency. Keep the optional calibration fields empty until the gate explained below is available.
6. For the native Energy dashboard, open Settings → Dashboards → Energy → solar production configuration. Keep the existing **actual production energy meter** and select the new forecast provider if available. Do not use forecast sensors as actual consumed/generated energy counters.
7. The integration can run alongside Forecast.Solar. Do not delete the existing provider until you have compared actual production on uncurtailed days. Existing EPEVER Solar and Batumi Glass are independent and unchanged.

To revise settings, use the integration's **Reconfigure** action. Both English and Georgian Home Assistant translations are included. City centre coordinates are used; mountains, shade and roof geometry beyond tilt/azimuth are not resolved. The source condition from Amindi is Georgian even in English UI.

## What it provides

- Energy today, tomorrow, today remaining, next clock hour, next seven days.
- Current clock-hour mean power, today's peak hourly average power and its starting time.
- Independent MPPT 1 and MPPT 2 daily forecasts.
- Open-Meteo-only baseline, Amindi status and coverage, source condition, calibration factor and last successful update.
- Native Energy dashboard forecast (Wh indexed by period start); forecasts are not measurements.
- The read-only action `georgia_solar_forecast.get_forecast` returns up to 168 period rows with units Wh and average W, both MPPTs, baseline and local weather. If more than one instance exists, select the appropriate config entry.
- Optional native-card dashboard: see [dashboard-example.yaml](dashboard-example.yaml).

## How the forecast is calculated

- Open-Meteo returns hourly global tilted irradiance (GTI), temperature and cloud cover. Each active plane uses its own tilt and orientation; identical geometry shares a request. UTC end timestamps become the correct preceding-hour start (Asia/Tbilisi at display time).
- DC panel energy estimates use Wp × GTI/1000 × approximate cell temperature derating × configurable efficiency. Model: NOCT 45°C, temperature coefficient −0.4%/°C. These are generic assumptions. This is an available-PV estimate, not a prediction of curtailed generation or AC inverter throughput.
- Amindi's public hourly web page contains date/hour/weather-condition data. The parser validates this structure and independently handles source failure. The categories are qualitative **cloud proxies**, not measured cloud percentage. A bounded correction to the Open-Meteo baseline uses differences between the proxy and Open-Meteo cloud cover. A 25% default blend caps each adjustment at ±8.75%; ambiguous descriptions do not modify the estimate. Set 0% to use the baseline only while still displaying local weather. This is experimental, not validated against actual production.
- Refreshes every 30 minutes. If Amindi is absent, the forecast remains Open-Meteo only and the source status shows incomplete/unavailable. If Open-Meteo is unavailable, forecast entities become unavailable rather than reporting zero or fabricated estimates. Missing hours are omitted, complete-day totals are unavailable when any hour is absent. Data older than two hours is unavailable.
- Seven days including today; daily totals refer to a forecast (not actual energy generated earlier today). The remainder assumes constant mean W inside each predicted hour.
- API free-tier conditions and usage restrictions apply; [Open-Meteo terms](https://open-meteo.com/en/terms), data attribution: [Open-Meteo](https://open-meteo.com/). Amindi.org provides public forecast pages, not a documented supported API for this integration; markup and terms may change. We request its public page at the same 30-minute refresh rate, without attempting to bypass access controls. No API key needed with current personal-use endpoints.

## Optional automatic calibration (off by default)

Only enable if you can supply **both** a fresh actual PV power sensor (W or kW) and a binary sensor that is on **only** when measured solar production is genuinely unrestricted (no full-battery curtailment, charging-limit, output limit or other reduction; use your own hardware-specific evidence). A production sensor alone is insufficient.

The integration samples actual PV power once a minute, integrates contiguous valid samples by clock hour, rejects gaps, incomplete hours, low-light hours (<300 Wh baseline), and ratios outside 0.5–1.5. The last 48 accepted hourly ratios are stored locally; after at least five, a median-based correction limited to 0.7–1.3 is applied to the next refreshed hybrid forecast. Reconfiguration invalidates old calibration settings. No inverter control commands are sent. This logic is experimentally model-tested; verify with your actual installation before relying on it.

## ქართულად

**Georgia Solar Forecast** არის დამოუკიდებელი ინტეგრაცია საქართველოსთვის. ამინდის პირობებს ვიღებთ Amindi.org-დან, პანელებზე მზის რადიაციას — Open-Meteo-დან.

- დაყენება: Marketplace → Add from link → ზემოთ მითითებული GitHub-ის მისამართი → Install → Restart → Devices & services → Add integration.
- შეიყვანეთ ქალაქი, თითოეული MPPT-ის პანელების ჯამური ნომინალური ვატები, დახრა და მიმართულება (სამხრეთი 180°).
- მეორე MPPT-ის სიმძლავრე 0 ნიშნავს, რომ ის არ გამოიყენება.
- ავტომატური დაკალიბრება თავიდან გამორთულია. ის მხოლოდ მაშინ ჩართეთ, თუ რეალური PV სიმძლავრის სენსორი და შეუზღუდავი გენერაციის საიმედო ბინარული სენსორი გაქვთ.
- არსებული EPEVER Solar, Batumi Glass და Forecast.Solar ხელუხლებელია.
- პროგნოზის სიზუსტე უნდა შეფასდეს რეალური, შეუზღუდავი გამომუშავების დღეებზე. Amindi-ს კორექცია ექსპერიმენტულია; მონაცემების წყაროების ცვლილებებზე ინტეგრაცია არასრულ მონაცემებს ნულად არ მიიჩნევს.

## Development and tests

```sh
python -m unittest discover -s tests -v
python -m compileall -q custom_components tests
# Optional, explicit live network test (requires aiohttp):
PYTHONPATH=. python tests/live_smoke.py
```

Validation: 19 deterministic model tests passed; the live Batumi smoke test joined 168 matching hours from both sources. A separate smoke test loaded the actual integration in Home Assistant Core 2026.11.3, 2026.12.4 and 2027.1.0b0 with simulated weather inputs, verified the configuration flow, 16 sensor entities, native Energy forecast response, read-only action and unloading. Run it with Python 3.14 and Home Assistant installed: `PYTHONPATH=. python tests/ha_smoke.py`. Still experimental: field validation with an actual inverter and local Home Assistant installation is required before considering this stable.

MIT License.
