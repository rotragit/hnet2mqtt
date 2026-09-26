# Monobloc model profiles

## 1. Scope

v0.5.7 deliberately implements residual-energy profiles for **monobloc** Hi-Therma systems only. Split systems have different physical load boundaries (separate indoor/outdoor electronics, circulator placement, etc.) and require their own measurements before the same estimator can be used safely.

The decoder architecture allows explicit parameters so model profiles are a convenience, not a hidden assumption.

## 2. Selection precedence

For candidate energy estimation:

```text
explicit numeric YAML override
        ↓
known built-in model profile
        ↓
no value -> estimator remains unavailable/disabled
```

An explicitly configured model must not be silently replaced by a guessed model.

Future bus-based model detection should be advisory unless a stable, unique identifier is actually mapped.

## 3. AHZ-044HCDS1 reference profile

Current v0.5.7 profile:

```text
model                    AHZ-044HCDS1
fan model                ZWB278D04A
fan nominal power        102 W
fan nominal speed        920 rpm
pump model               Para 25-130/9-87/IPWM1-3
pump nominal max power   87 W
standby whole-unit       8 W          empirical
circulation whole-unit   99 W         empirical
ODU-active residual      82 W         empirical/calibrated candidate (code key: fan_fallback_w)
0x0A thermal scale       0.05 kW/raw  live-power candidate
```

The code stores these as engineering metadata/candidates, not protocol semantics.

### Why nominal pump power is not used directly

The measured ~99 W circulation-only state is a whole-machine power state. It is more useful for the corrected electrical balance than blindly assigning 87 W to the pump, because it automatically includes base electronics energized at the same time.

### Why the 82 W term is not called fan power

The outdoor fan is modulating, and no fan RPM/step field has been confirmed on the observed H-NET traffic. The current 82 W value was obtained from the residual whole-unit energy balance while the ODU was active. It may include fan, inverter electronics and other auxiliaries. The configuration key remains `fan_fallback_w` for compatibility, but documentation treats it as an **ODU-active residual**.

## 4. Planned model table

Hisense documentation identifies additional Hi-Therma monobloc sizes. Before adding a profile, collect for each model:

```text
exact model code
fan motor code
fan nominal power / rpm
circulator model and nominal max input
number of fans, if applicable
relevant heater configuration
validated standby whole-unit power
validated circulation-only whole-unit power
OP64 Output-energy scale/layout check against wired-controller Energy Data
0x0A live-power scale check against OP64 bucket energy
OP94 check against independent input meter
```

Do not infer one model's residual loads from another solely by nominal heat-pump capacity.

## 5. Model identification from H-NET

No confirmed H-NET field currently identifies `AHZ-044HCDS1` directly.

The desired future behavior is:

```text
configured model -> authoritative
otherwise detected model ID -> advisory/default profile
otherwise explicit manual parameters -> supported
otherwise corrected-COP estimator stays disabled
```

Potential model-identification fields should be accepted only after comparing multiple physical models. Frequency range, temperatures, or other operating behavior are not sufficient identifiers.


### v0.5.7 correction

The former `thermal_0a_kw_per_raw=0.05` profile value has been removed. `0x0A` is retained raw only; OP64 supplies native thermal energy for COP.
