# Few-shot examples — template (replaces {{FEW_SHOT_EXAMPLES}} in the system prompt)

<!--
HOW TO USE
- Use 5 real, de-identified ABPM reports that are NOT among the 90 study reports or the pilot reports.
- Give the model and BOTH nephrologists exactly the same 5 cases, with the same expected outputs.
- Make each expected output with 06_reference_calculator.py, then write Item 17 by hand following Section 6.
  The supervisor signs off on all 5 outputs before use.
- Recommended mix (one report can cover more than one feature):
    FS-01  Dipper, no hypertension on ABPM, office BP high, untreated  -> white-coat hypertension
    FS-02  Reverse dipper + nocturnal hypertension                    -> both high-risk flags
    FS-03  Masked hypertension (office < 140/90, ABPM high), on treatment -> treated_label = true
    FS-04  Borderline: a value within 2 mmHg of a threshold or dip% near 10 -> certainty "probable"
    FS-05  Inadequate study (< 7 valid asleep readings, or no sleep source) -> stop at Step 0
- The block below is a SYNTHETIC example for format only. Delete it once the 5 real examples are ready.
-->

## 9. Worked examples

The examples show the required reasoning outcome and output format. They are not part of the study data. Do not copy their numbers.

### Example FS-EXAMPLE (synthetic, format only)

INPUT:
```json
{"report_code":"FS-EXAMPLE (SYNTHETIC – format only, not a real patient)","patient":{"age":54,"sex":"male","on_antihypertensive_treatment":false,"rhythm":"sinus","office_bp":{"sbp":138,"dbp":86}},"sleep_data":{"actigraphy":null,"position":null,"diary":{"sleep_start":"23:00","sleep_end":"06:30"}},"expected_readings":48,"artifact_reported":false,"readings":[{"time":"08:00","sbp":141,"dbp":88,"hr":70,"valid":true},{"time":"08:30","sbp":146,"dbp":90,"hr":70,"valid":true},{"time":"09:00","sbp":140,"dbp":87,"hr":70,"valid":true},{"time":"09:30","sbp":136,"dbp":85,"hr":70,"valid":true},{"time":"10:00","sbp":143,"dbp":89,"hr":70,"valid":true},{"time":"10:30","sbp":145,"dbp":90,"hr":70,"valid":false},{"time":"11:00","sbp":137,"dbp":86,"hr":70,"valid":true},{"time":"11:30","sbp":138,"dbp":86,"hr":70,"valid":true},{"time":"12:00","sbp":146,"dbp":90,"hr":70,"valid":true},{"time":"12:30","sbp":143,"dbp":89,"hr":70,"valid":true},{"time":"13:00","sbp":136,"dbp":85,"hr":70,"valid":true},{"time":"13:30","sbp":141,"dbp":88,"hr":70,"valid":true},{"time":"14:00","sbp":146,"dbp":90,"hr":70,"valid":true},{"time":"14:30","sbp":141,"dbp":88,"hr":70,"valid":true},{"time":"15:00","sbp":136,"dbp":85,"hr":70,"valid":true},{"time":"15:30","sbp":143,"dbp":89,"hr":70,"valid":true},{"time":"16:00","sbp":146,"dbp":90,"hr":70,"valid":true},{"time":"16:30","sbp":138,"dbp":86,"hr":70,"valid":true},{"time":"17:00","sbp":137,"dbp":86,"hr":70,"valid":true},{"time":"17:30","sbp":145,"dbp":90,"hr":70,"valid":true},{"time":"18:00","sbp":144,"dbp":89,"hr":70,"valid":true},{"time":"18:30","sbp":136,"dbp":85,"hr":70,"valid":true},{"time":"19:00","sbp":140,"dbp":87,"hr":70,"valid":true},{"time":"19:30","sbp":146,"dbp":90,"hr":70,"valid":true},{"time":"20:00","sbp":141,"dbp":88,"hr":70,"valid":true},{"time":"20:30","sbp":136,"dbp":85,"hr":70,"valid":true},{"time":"21:00","sbp":142,"dbp":88,"hr":70,"valid":true},{"time":"21:30","sbp":146,"dbp":90,"hr":70,"valid":true},{"time":"22:00","sbp":139,"dbp":87,"hr":70,"valid":true},{"time":"22:30","sbp":137,"dbp":86,"hr":70,"valid":true},{"time":"23:00","sbp":132,"dbp":78,"hr":60,"valid":false},{"time":"23:30","sbp":131,"dbp":77,"hr":60,"valid":true},{"time":"00:00","sbp":123,"dbp":73,"hr":60,"valid":true},{"time":"00:30","sbp":126,"dbp":75,"hr":60,"valid":true},{"time":"01:00","sbp":133,"dbp":78,"hr":60,"valid":true},{"time":"01:30","sbp":129,"dbp":76,"hr":60,"valid":true},{"time":"02:00","sbp":123,"dbp":73,"hr":60,"valid":true},{"time":"02:30","sbp":128,"dbp":76,"hr":60,"valid":true},{"time":"03:00","sbp":133,"dbp":78,"hr":60,"valid":true},{"time":"03:30","sbp":127,"dbp":75,"hr":60,"valid":true},{"time":"04:00","sbp":123,"dbp":73,"hr":60,"valid":true},{"time":"04:30","sbp":131,"dbp":77,"hr":60,"valid":true},{"time":"05:00","sbp":132,"dbp":78,"hr":60,"valid":true},{"time":"05:30","sbp":124,"dbp":74,"hr":60,"valid":true},{"time":"06:00","sbp":125,"dbp":74,"hr":60,"valid":true},{"time":"06:30","sbp":152,"dbp":90,"hr":70,"valid":true},{"time":"07:00","sbp":148,"dbp":88,"hr":70,"valid":true},{"time":"07:30","sbp":142,"dbp":85,"hr":70,"valid":true}],"device_summary":{"note":"optional; device default day/night windows, reference only"}}
```

OUTPUT:
```json
{
  "report_code": "FS-EXAMPLE (SYNTHETIC – format only, not a real patient)",
  "protocol_version": "1.1-siia",
  "item01_adequacy": {
    "valid_percent": 95.8,
    "valid_awake": 32,
    "valid_asleep": 14,
    "artifact": false,
    "sleep_source_available": true,
    "result": "adequate",
    "reason": null,
    "citations": [
      "PROTOCOL"
    ]
  },
  "item02_sleep_window": {
    "source": "diary",
    "sleep_start": "23:00",
    "sleep_end": "06:30",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item03_mean_24h": {
    "sbp": 137.3,
    "dbp": 84.0
  },
  "item04_mean_awake": {
    "sbp": 141.5,
    "dbp": 87.7
  },
  "item05_mean_asleep": {
    "sbp": 127.7,
    "dbp": 75.5
  },
  "item06_dip_percent_sbp": 9.7,
  "item07_htn_24h": {
    "result": "yes",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item08_htn_awake": {
    "result": "yes",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item09_htn_asleep": {
    "result": "yes",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item10_dipping": {
    "result": "non_dipper",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item11_white_coat": {
    "result": "no",
    "treated_label": false,
    "citations": [
      "PROTOCOL"
    ]
  },
  "item12_masked": {
    "result": "yes",
    "treated_label": false,
    "citations": [
      "PROTOCOL"
    ]
  },
  "item13_bpv": {
    "sd_awake": 4.2,
    "sd_asleep": 3.8,
    "hours_awake": 16.0,
    "hours_asleep": 7.5,
    "wsd_sbp": 4.1,
    "category": "normal",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item14_morning_surge": {
    "post_wake_mean_sbp": 147.3,
    "sleep_trough_sbp": 124.5,
    "surge_mmhg": 22.8,
    "category": "normal",
    "citations": [
      "PROTOCOL"
    ]
  },
  "item15_high_risk_flags": {
    "flags": [
      "nocturnal_hypertension"
    ],
    "other_description": null,
    "citations": [
      "PROTOCOL"
    ]
  },
  "item16_certainty": {
    "level": "probable",
    "reason": "value within margin of threshold: office, dip%"
  },
  "item17_summary_fa": [
    "بر اساس آستانه‌های ESH 2023، پرفشاری خون ۲۴ ساعته، روزانه و شبانه وجود دارد و میانگین ۲۴ ساعته 137.3/84.0 میلی‌متر جیوه است.",
    "الگوی افت شبانه Non-dipper با افت سیستولیک 9.7 درصد است و با فشار مطب 138/86، پرفشاری خون نهفته وجود دارد.",
    "یافته پرخطر پرفشاری خون شبانه وجود دارد و سطح قطعیت تفسیر محتمل است."
  ]
}
```

### Example FS-01
INPUT:
```json
{{FS-01 input JSON}}
```
OUTPUT:
```json
{{FS-01 expected output JSON (approved by supervisor)}}
```

<!-- Repeat for FS-02 … FS-05 -->
