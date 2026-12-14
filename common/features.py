"""Feature definitions shared by the dataset builder, training, the live controller
and the ESP32 header generator. Every feature is known at the moment the card is tapped,
before the child answers (no leakage from the answer itself)."""
import math

STATIONS = ["ST1", "ST2", "ST3", "ST4", "ST5"]
AGE_BANDS = ["6-7", "8-9", "10-12"]

def age_band(age):
    return "6-7" if age <= 7 else ("8-9" if age <= 9 else "10-12")

def prior_logit(prior_n, prior_correct):
    # smoothed first-try rate of this child earlier in the same visit (Beta(1.5,0.5) prior ~ 0.75)
    r = (prior_correct + 1.5) / (prior_n + 2.0)
    return math.log(r / (1 - r))

# ordered feature names.
# v1 = station + age band (first model).  v2 = v1 + group visit + behaviour (second model).
# v3 = DEPLOYED (6 Dec 2026): v2 without age band and group, because our ticket desk does not ask for
#      either. Every v3 input is computed by the server from the card's own taps and answers today.
V1_FEATURES = ["st_ST2", "st_ST3", "st_ST4", "st_ST5", "age_8_9", "age_10_12"]
V2_FEATURES = V1_FEATURES + ["group", "log_dwell", "order_k", "prior_logit", "prior_n", "late", "weekend"]
V3_FEATURES = ["st_ST2", "st_ST3", "st_ST4", "st_ST5", "log_dwell", "order_k", "prior_logit", "prior_n", "late", "weekend"]

def time_slot(ts, weekend):
    """B1 baseline cell: 'we' (weekend), 'am' (weekday before 12:00) or 'pm' (weekday from 12:00).
    ts is an ISO timestamp string or a datetime."""
    hour = int(ts[11:13]) if isinstance(ts, str) else ts.hour
    return "we" if int(weekend) else ("am" if hour < 12 else "pm")

def feature_row(station, band, group, dwell_min, order_k, prior_n, prior_correct, late, weekend):
    d = max(1.0, min(40.0, float(dwell_min)))
    return {
        "st_ST2": 1.0 if station == "ST2" else 0.0,
        "st_ST3": 1.0 if station == "ST3" else 0.0,
        "st_ST4": 1.0 if station == "ST4" else 0.0,
        "st_ST5": 1.0 if station == "ST5" else 0.0,
        "age_8_9": 1.0 if band == "8-9" else 0.0,
        "age_10_12": 1.0 if band == "10-12" else 0.0,
        "group": float(group),
        "log_dwell": math.log(d / 10.0),
        "order_k": float(order_k),
        "prior_logit": prior_logit(prior_n, prior_correct),
        "prior_n": float(prior_n),
        "late": float(late),
        "weekend": float(weekend),
    }

def predict(model, feats):
    z = model["intercept"]
    for name, w in zip(model["features"], model["coef"]):
        z += w * feats[name]
    return 1.0 / (1.0 + math.exp(-z))
