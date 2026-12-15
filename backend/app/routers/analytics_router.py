from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_
from backend.app.database import get_db
from backend.app.models import User, ReportFile, RawReading, ValidationFinding, ShiftCalculation
from backend.app.auth import get_current_user
from backend.app.config import settings

router = APIRouter(prefix="/analytics", tags=["Energy Analytics & Insights"])

def format_time_12h(ts_str: str) -> str:
    if not ts_str:
        return ""
    s = str(ts_str).strip()
    if "AM" in s.upper() or "PM" in s.upper():
        return s
    parts = s.split(" ")
    time_part = parts[1] if len(parts) > 1 else parts[0]
    toks = time_part.split(":")
    if len(toks) >= 2:
        try:
            hr = int(toks[0])
            minute = int(toks[1])
            ampm = "AM" if hr < 12 else "PM"
            hr12 = hr % 12 or 12
            return f"{hr12:02d}:{minute:02d} {ampm}"
        except ValueError:
            pass
    return s

def format_timestamp_12h(ts_str: str) -> str:
    if not ts_str:
        return ""
    s = str(ts_str).strip()
    parts = s.split(" ")
    if len(parts) > 1:
        date_part = parts[0]
        time_part = parts[1]
        return f"{date_part} {format_time_12h(time_part)}"
    return format_time_12h(s)

@router.get("/dashboard")
def get_dashboard_data(
    report_id: Optional[int] = Query(None, description="Report ID or None for combined view"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = db.query(ReportFile)
    if report_id:
        reports = query.filter(ReportFile.id == report_id).all()
        if not reports:
            return {
                "total_reports": 0,
                "reports_list": [],
                "kpis": {},
                "timeline": {},
                "motor_categories": {},
                "expellers": [],
                "kohlus": [],
                "is_empty": True
            }
    else:
        reports = query.order_by(ReportFile.id.asc()).all()

    if not reports:
        return {
            "total_reports": 0,
            "reports_list": [],
            "kpis": {},
            "timeline": {},
            "motor_categories": {},
            "expellers": [],
            "kohlus": [],
            "is_empty": True
        }

    # Aggregate across selected report(s)
    main_incomer_total = 0.0
    dg_incomer_total = 0.0
    pcc_feeders_total = 0.0
    expeller_incomers_total = 0.0
    expeller_motors_total = 0.0
    kohlu_incomers_total = 0.0
    kohlu_motors_raw_total = 0.0
    kohlu_motors_cleaned_total = 0.0
    
    total_overloads = 0
    total_idles = 0
    total_breakdowns = 0
    total_anomalies = 0

    timeline_labels = []
    timeline_main = []
    timeline_expellers = []
    timeline_kohlus = []
    timeline_utilities = []
    
    reports_info = []
    
    for r in reports:
        reports_info.append({
            "id": r.id,
            "filename": r.filename,
            "report_name": r.report_name,
            "time_range": r.time_range,
            "validation_status": r.validation_status
        })
        
        meta = r.metadata_json or {}
        bal = meta.get("balance", {})
        
        main_incomer_total += bal.get("main_incomer_kwh", 0.0)
        dg_incomer_total += bal.get("dg_incomer_kwh", 0.0)
        pcc_feeders_total += bal.get("pcc_total_feeders_kwh", 0.0)
        expeller_incomers_total += bal.get("total_expeller_incomers_kwh", 0.0)
        expeller_motors_total += bal.get("total_expeller_motors_kwh", 0.0)
        kohlu_incomers_total += bal.get("total_kohlu_incomers_kwh", 0.0)
        kohlu_motors_raw_total += bal.get("total_kohlu_motors_raw_kwh", 0.0)
        kohlu_motors_cleaned_total += bal.get("total_kohlu_motors_cleaned_kwh", 0.0)
        
        # Timeline concat
        t = bal.get("timeline", {})
        if t:
            raw_lbls = t.get("labels", [])
            timeline_labels.extend([format_time_12h(lbl) for lbl in raw_lbls])
            timeline_main.extend(t.get("main_incomer", []))
            timeline_expellers.extend(t.get("expellers", []))
            timeline_kohlus.extend(t.get("kohlus", []))
            timeline_utilities.extend(t.get("utilities", []))

    # Health Time-Series & Summary Aggregation
    health_timeline_healthy = []
    health_timeline_normal = []
    health_timeline_idle = []
    health_timeline_overload = []
    health_timeline_stopped = []
    health_timeline_missing = []
    health_timeline_anomaly = []
    total_healthy_all = 0
    total_normal_all = 0
    total_idle_all = 0
    total_overload_all = 0
    total_stopped_all = 0
    total_missing_all = 0
    total_anomaly_all = 0

    for r in reports:
        meta = r.metadata_json or {}
        bal = meta.get("balance", {})
        ht = bal.get("health_timeline", {})
        if ht:
            health_timeline_healthy.extend(ht.get("healthy", []))
            health_timeline_normal.extend(ht.get("normal", []))
            health_timeline_idle.extend(ht.get("idle", []))
            health_timeline_overload.extend(ht.get("overload", []))
            health_timeline_stopped.extend(ht.get("stopped", []))
            health_timeline_missing.extend(ht.get("missing", []))
            health_timeline_anomaly.extend(ht.get("anomaly", []))
            
        hs = bal.get("health_summary", {})
        if hs:
            total_healthy_all += hs.get("healthy_count", 0)
            total_normal_all += hs.get("normal_count", 0)
            total_idle_all += hs.get("idle_count", 0)
            total_overload_all += hs.get("overload_count", 0)
            total_stopped_all += hs.get("stopped_count", 0)
            total_missing_all += hs.get("missing_count", 0)
            total_anomaly_all += hs.get("anomaly_count", 0)

    # Findings counts from database
    rep_ids = [r.id for r in reports]
    findings = db.query(ValidationFinding).filter(ValidationFinding.report_file_id.in_(rep_ids)).all()
    
    for f in findings:
        if f.category == "OVERLOAD":
            total_overloads += 1
        elif f.category == "IDLE_RUNNING":
            total_idles += 1
        elif f.category == "BREAKDOWN_OR_OFFLINE":
            total_breakdowns += 1
        elif f.category in ("TELEMETRY_SPIKE", "DUPLICATE_COLUMN", "SUM_DISCREPANCY"):
            total_anomalies += 1

    first_report_balance = (reports[0].metadata_json or {}).get("balance", {}) if reports else {}
    motor_categories = first_report_balance.get("motor_categories", {})
    expellers = first_report_balance.get("expellers", [])
    kohlus = first_report_balance.get("kohlus", [])

    total_active_all = total_healthy_all + total_normal_all + total_idle_all + total_overload_all
    overall_health_score = round((total_healthy_all / total_active_all * 100.0), 1) if total_active_all > 0 else 0.0

    return {
        "selected_report_id": report_id,
        "reports_count": len(reports),
        "reports_list": reports_info,
        "kpis": {
            "main_incomer_kwh": round(main_incomer_total, 2),
            "dg_incomer_kwh": round(dg_incomer_total, 2),
            "pcc_feeders_total_kwh": round(pcc_feeders_total, 2),
            "expeller_incomers_kwh": round(expeller_incomers_total, 2),
            "expeller_motors_deduped_kwh": round(expeller_motors_total, 2),
            "kohlu_incomers_kwh": round(kohlu_incomers_total, 2),
            "kohlu_motors_raw_kwh": round(kohlu_motors_raw_total, 2),
            "kohlu_motors_cleaned_kwh": round(kohlu_motors_cleaned_total, 2),
            "total_overload_events": total_overloads,
            "total_idle_events": total_idles,
            "total_breakdowns": total_breakdowns,
            "total_anomalies": total_anomalies,
            "distribution_loss_kwh": round(expeller_incomers_total - expeller_motors_total, 2)
        },
        "health_summary": {
            "health_score_pct": overall_health_score,
            "healthy_count": total_healthy_all,
            "normal_count": total_normal_all,
            "idle_count": total_idle_all,
            "overload_count": total_overload_all,
            "stopped_count": total_stopped_all,
            "missing_count": total_missing_all,
            "anomaly_count": total_anomaly_all
        },
        "timeline": {
            "labels": timeline_labels,
            "main_incomer": timeline_main,
            "expellers": timeline_expellers,
            "kohlus": timeline_kohlus,
            "utilities": timeline_utilities
        },
        "health_timeline": {
            "labels": timeline_labels,
            "healthy": health_timeline_healthy,
            "normal": health_timeline_normal,
            "idle": health_timeline_idle,
            "overload": health_timeline_overload,
            "stopped": health_timeline_stopped,
            "missing": health_timeline_missing,
            "anomaly": health_timeline_anomaly
        },
        "motor_categories": motor_categories,
        "expellers": expellers,
        "kohlus": kohlus
    }

@router.get("/machines")
def get_machine_readings(
    report_id: int = Query(..., description="Report ID"),
    section: Optional[str] = Query(None, description="Optional section filter (e.g. 'EXPELLER', 'KOHLU', 'PCC')"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = db.query(ShiftCalculation).filter(ShiftCalculation.report_file_id == report_id)
    if section:
        s_upper = section.upper()
        if s_upper == "EXPELLER":
            query = query.filter(ShiftCalculation.source_name.ilike("%EXPELLER%"))
        elif s_upper == "KOHLU":
            query = query.filter(ShiftCalculation.source_name.ilike("%KOHLU%"))
        elif s_upper == "PCC":
            query = query.filter(or_(
                ShiftCalculation.location.ilike("%POWER HOUSE%"),
                ShiftCalculation.source_name.ilike("%INC%"),
                ShiftCalculation.source_name.ilike("%PANEL%")
            ))
            
    calcs = query.order_by(ShiftCalculation.col_index.asc()).all()
    out = []
    for c in calcs:
        out.append({
            "col_index": c.col_index,
            "source_name": c.source_name,
            "location": c.location,
            "motor_hp": c.motor_hp,
            "rated_15m_kwh": c.rated_15m_kwh,
            "excel_min": c.excel_min,
            "excel_max": c.excel_max,
            "excel_avg": c.excel_avg,
            "excel_sum": c.excel_sum,
            "calc_min": c.calc_min,
            "calc_max": c.calc_max,
            "calc_avg": c.calc_avg,
            "calc_sum": c.calc_sum,
            "count_valid": c.count_valid,
            "count_zero": c.count_zero,
            "count_blank": c.count_blank,
            "count_overload": c.count_overload,
            "count_idle": c.count_idle,
            "avg_load_pct": c.avg_load_pct,
            "sum_verified": c.sum_verified,
            "verification_diff": c.verification_diff
        })
    return out

@router.get("/expeller-detail")
def get_expeller_detail(
    expeller_num: int = Query(1, ge=1, le=5, description="Expeller Number (1 to 5)"),
    report_id: Optional[int] = Query(None, description="Report ID or None for combined view"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    EXPELLER_MAPPING = {
        1: {
            "panel_name": "EXPELLER 1 MCC PANEL",
            "incomer_col": 2,
            "incomer_name": "INC EXPELLER 1 1 F1",
            "motors": [
                ("P1", 3, 75, "Main Worm Crushing Drive"),
                ("P2", 4, 60, "Secondary Squeezer Drive"),
                ("P3", 5, 60, "Deep Press Extraction Drive"),
                ("P4", 6, 50, "Seed Feeder & Hopper Drive"),
                ("P5", 7, 50, "Cake Discharge Drive"),
            ]
        },
        2: {
            "panel_name": "EXPELLER 2 MCC PANEL",
            "incomer_col": 8,
            "incomer_name": "INC EXPELLER 2 1 F1",
            "motors": [
                ("P1", 9, 75, "Main Worm Crushing Drive"),
                ("P2", 10, 60, "Secondary Squeezer Drive"),
                ("P3", 11, 60, "Deep Press Extraction Drive"),
                ("P4", 12, 50, "Seed Feeder & Hopper Drive"),
                ("P5", 13, 50, "Cake Discharge Drive"),
            ]
        },
        3: {
            "panel_name": "EXPELLER 3 MCC PANEL",
            "incomer_col": 14,
            "incomer_name": "INC EXPELLER 3 1 F1",
            "motors": [
                ("P1", 15, 75, "Main Worm Crushing Drive"),
                ("P2", 16, 60, "Secondary Squeezer Drive"),
                ("P3", 17, 60, "Deep Press Extraction Drive"),
                ("P4", 18, 50, "Seed Feeder & Hopper Drive"),
                ("P5", 19, 50, "Cake Discharge Drive"),
            ]
        },
        4: {
            "panel_name": "EXPELLER 4 MCC PANEL",
            "incomer_col": 20,
            "incomer_name": "INC EXPELLER 4 1 F1",
            "motors": [
                ("P1", 21, 75, "Main Worm Crushing Drive"),
                ("P2", 22, 60, "Secondary Squeezer Drive"),
                ("P3", 23, 60, "Deep Press Extraction Drive"),
                ("P4", 24, 50, "Seed Feeder & Hopper Drive"),
                ("P5", 25, 50, "Cake Discharge Drive"),
            ]
        },
        5: {
            "panel_name": "EXPELLER 5 MCC PANEL",
            "incomer_col": 26,
            "incomer_name": "INC EXPELLER 5 1 F1",
            "motors": [
                ("P1", 27, 75, "Main Worm Crushing Drive"),
                ("P2", 28, 60, "Secondary Squeezer Drive"),
                ("P3", 29, 60, "Deep Press Extraction Drive"),
                ("P4", 30, 50, "Seed Feeder & Hopper Drive"),
                ("P5", 32, 50, "Cake Discharge Drive"),
            ]
        }
    }

    cfg = EXPELLER_MAPPING.get(expeller_num)
    if not cfg:
        raise HTTPException(status_code=400, detail="Invalid expeller number")

    if report_id:
        reports = db.query(ReportFile).filter(ReportFile.id == report_id).all()
    else:
        q = db.query(ReportFile)
        reports = q.order_by(ReportFile.id.desc()).all()

    if not reports:
        return {
            "expeller_num": expeller_num,
            "panel_name": cfg["panel_name"],
            "incomer_col": cfg["incomer_col"],
            "incomer_name": cfg["incomer_name"],
            "incomer_total_kwh": 0.0,
            "total_expeller_motor_kwh": 0.0,
            "overall_health_pct": 0.0,
            "is_empty": True,
            "motors": [
                {
                    "code": code,
                    "col_index": col_idx,
                    "hp": hp,
                    "description": desc,
                    "full_load_kw": round(hp * settings.HP_TO_KW_FACTOR, 2),
                    "load_pct": 0.0,
                    "status": "OFFLINE",
                    "status_label": "Awaiting Upload",
                    "min_kwh": 0.0,
                    "max_kwh": 0.0,
                    "avg_kwh": 0.0,
                    "sum_kwh": 0.0,
                    "total_kwh": 0.0,
                    "good_slots": 0,
                    "low_slots": 0,
                    "high_slots": 0,
                    "off_slots": 48,
                    "timeline": {"labels": [], "kwh": [], "colors": []},
                    "supervisory_alert": "Initial Setup: No SCADA report uploaded yet for this motor."
                } for code, col_idx, hp, desc in cfg["motors"]
            ]
        }

    report_ids = [r.id for r in reports]

    # Fetch Incomer readings
    inc_readings = db.query(RawReading).filter(
        RawReading.report_file_id.in_(report_ids),
        RawReading.col_index == cfg["incomer_col"]
    ).order_by(RawReading.report_file_id.asc(), RawReading.interval_index.asc()).all()

    inc_total = sum(r.numeric_value or 0.0 for r in inc_readings)

    # Fetch Motors
    motors_out = []
    total_expeller_motor_kwh = 0.0
    total_healthy_slots = 0
    total_active_slots = 0

    for code, col, hp, role in cfg["motors"]:
        readings = db.query(RawReading).filter(
            RawReading.report_file_id.in_(report_ids),
            RawReading.col_index == col
        ).order_by(RawReading.report_file_id.asc(), RawReading.interval_index.asc()).all()

        rated_15m = round((hp * settings.HP_TO_KW_FACTOR) / 4.0, 2)
        healthy_min = round(rated_15m * 0.50, 2)
        healthy_max = round(rated_15m * 0.80, 2)
        idle_min = round(rated_15m * 0.10, 2)
        idle_max = round(rated_15m * 0.40, 2)
        overload_threshold = round(rated_15m * 0.80, 2)

        timeline_labels = []
        timeline_values = []
        timeline_loads = []
        timeline_statuses = []

        h_count = 0
        normal_count = 0
        i_count = 0
        o_count = 0
        s_count = 0
        missing_count = 0
        m_total = 0.0
        max_reading = 0.0

        for r in readings:
            lbl = format_time_12h(r.timestamp_str) if r.timestamp_str else str(r.interval_index)
            if r.numeric_value is None:
                missing_count += 1
                timeline_labels.append(lbl)
                timeline_values.append(None)
                timeline_loads.append(None)
                timeline_statuses.append("NO_DATA")
                continue

            val = float(r.numeric_value)
            m_total += val
            if val > max_reading:
                max_reading = val

            load_pct = round((val / rated_15m * 100.0), 1) if rated_15m > 0 else 0.0
            
            # WhatsApp operating status
            if load_pct < 10.0:
                st = "STOPPED"
                s_count += 1
            elif load_pct > 80.0:
                st = "OVERLOAD"
                o_count += 1
            elif 50.0 <= load_pct <= 80.0:
                st = "HEALTHY"
                h_count += 1
            elif 10.0 <= load_pct < 40.0:
                st = "IDLE"
                i_count += 1
            else: # 40% to 50%
                st = "NORMAL"
                normal_count += 1

            timeline_labels.append(lbl)
            timeline_values.append(round(val, 2))
            timeline_loads.append(load_pct)
            timeline_statuses.append(st)

        total_expeller_motor_kwh += m_total
        total_healthy_slots += h_count
        active_slots = h_count + normal_count + i_count + o_count
        total_active_slots += active_slots

        total_rated_capacity = (len(readings) - missing_count) * rated_15m
        avg_load = round((m_total / total_rated_capacity * 100.0), 1) if (total_rated_capacity > 0) else 0.0

        # Calculate Min, Max, Avg, Sum
        vals_list = [round(float(r.numeric_value), 2) for r in readings if r.numeric_value is not None]
        val_min = min(vals_list) if vals_list else 0.0
        active_vals = [v for v in vals_list if v > 0]
        active_min = min(active_vals) if active_vals else 0.0
        val_max = max(vals_list) if vals_list else 0.0
        val_avg = round(sum(vals_list) / len(vals_list), 2) if vals_list else 0.0
        val_sum = round(sum(vals_list), 2) if vals_list else 0.0

        # General status based on sustained average load & persistent overloads
        if not vals_list:
            gen_status = "NO_DATA"
        elif m_total == 0 and missing_count == 0:
            gen_status = "STOPPED"
        elif m_total == 0 and missing_count > 0:
            gen_status = "NO_DATA"
        elif avg_load > 80.0:
            gen_status = "OVERLOAD"
        elif avg_load >= 50.0:
            gen_status = "HEALTHY"
        elif avg_load >= 40.0:
            gen_status = "NORMAL"
        else:
            gen_status = "IDLE"

        # Actionable supervisory notes in simple, concise English
        slot_word_high = "interval" if o_count == 1 else "intervals"
        slot_word_idle = "interval" if i_count == 1 else "intervals"

        if not vals_list:
            alert = f"Standby: Motor OFF for {missing_count} interval(s) (0 kWh recorded)."
        elif m_total == 0 and missing_count > 0:
            alert = f"Standby: Motor OFF across {missing_count} interval(s) (0 kWh recorded)."
        elif m_total == 0 and missing_count == 0:
            alert = "Standby: Unit inactive with 0 kWh recorded."
        elif gen_status == "OVERLOAD":
            alert = f"High Load: Sustained >80% load in {o_count} {slot_word_high} (Peak: {round(max_reading, 2)} kWh). Check seed feed gate."
        elif gen_status == "HEALTHY":
            if o_count > 0:
                alert = f"Optimal: Steady at {avg_load}% avg load ({h_count} slots good, {o_count} {slot_word_high} peak up to {round(max_reading, 2)} kWh)."
            elif i_count > 0:
                alert = f"Optimal: Running steady at {avg_load}% avg load with {i_count} light intervals."
            else:
                alert = f"Optimal: 100% stable run in 50%–80% target zone (Avg: {avg_load}%)."
        elif gen_status == "NORMAL":
            alert = f"Normal: Operating at {avg_load}% avg load with {h_count} good and {i_count} low intervals."
        else: # IDLE
            alert = f"Low Load: Operating below 40% in {i_count} {slot_word_idle} (Avg: {avg_load}%). Check seed feed hopper."

        if missing_count and vals_list and m_total > 0:
            alert = f"Standby: Motor OFF in {missing_count} interval(s) (0 kWh). {alert}"

        motors_out.append({
            "code": code,
            "name": f"{code} ({hp} HP)",
            "role": role,
            "col_index": col,
            "hp": hp,
            "kw": round(hp * settings.HP_TO_KW_FACTOR, 2),
            "rated_15m_kwh": rated_15m,
            "healthy_min_kwh": healthy_min,
            "healthy_max_kwh": healthy_max,
            "idle_min_kwh": idle_min,
            "idle_max_kwh": idle_max,
            "overload_threshold_kwh": overload_threshold,
            "avg_load_pct": avg_load,
            "current_status": gen_status,
            "total_kwh": round(m_total, 2),
            "min_kwh": val_min,
            "active_min_kwh": active_min,
            "max_kwh": val_max,
            "avg_kwh": val_avg,
            "sum_kwh": val_sum,
            "healthy_count": h_count,
            "normal_count": normal_count,
            "idle_count": i_count,
            "overload_count": o_count,
            "stopped_count": s_count,
            "missing_count": missing_count,
            "supervisory_alert": alert,
            "timeline": {
                "labels": timeline_labels,
                "values": timeline_values,
                "load_pcts": timeline_loads,
                "statuses": timeline_statuses
            }
        })

    expeller_health_score = round((total_healthy_slots / total_active_slots * 100.0), 1) if total_active_slots > 0 else 0.0

    return {
        "expeller_num": expeller_num,
        "panel_name": cfg["panel_name"],
        "incomer_name": cfg["incomer_name"],
        "incomer_total_kwh": round(inc_total, 2),
        "motors_total_kwh": round(total_expeller_motor_kwh, 2),
        "health_score_pct": expeller_health_score,
        "loss_kwh": round(inc_total - total_expeller_motor_kwh, 2),
        "motors": motors_out
    }

@router.get("/all-expellers-detail")
def get_all_expellers_detail(
    report_id: Optional[int] = Query(None, description="Report ID or None for combined view"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns telemetry and motor status for all 5 Expeller MCC Panels (all 25 motors)."""
    results = []
    for exp_num in range(1, 6):
        try:
            detail = get_expeller_detail(expeller_num=exp_num, report_id=report_id, db=db, current_user=current_user)
            results.append(detail)
        except Exception:
            continue
    return results

KOHLU_MAPPING = {
    1: {
        "panel_name": "KOHLU PANEL 1 (SECTION 1)",
        "incomer_col": 33,  # AG: INC KOHLU 1 1 F1 (total reading, ignored from motor list)
        "incomer_name": "INC KOHLU 1 1 F1",
        "motors": [
            ("K1", 34, 40, "Kohlu Cold Press Extraction Unit 1", "KOHLU 1 2 F1"),
            ("K2", 35, 40, "Kohlu Cold Press Extraction Unit 2", "KOHLU_2_2F2"),
            ("K3", 36, 40, "Kohlu Cold Press Extraction Unit 3", "KOHLU 3 2 F3"),
            ("K4", 37, 40, "Kohlu Cold Press Extraction Unit 4", "KOHLU 4 2 F4"),
            ("K5", 38, 40, "Kohlu Cold Press Extraction Unit 5", "KOHLU 5 2 F5"),
            ("K6", 39, 40, "Kohlu Cold Press Extraction Unit 6", "KOHLU 6 1 F4"),
        ]
    },
    2: {
        "panel_name": "KOHLU PANEL 2 (SECTION 2)",
        "incomer_col": 40,  # AN: INC KOHLU 2 1 F1 (total reading, ignored from motor list)
        "incomer_name": "INC KOHLU 2 1 F1",
        "motors": [
            ("K7", 41, 40, "Kohlu Cold Press Extraction Unit 7", "KOHLU 7 1 F4"),
            ("K8", 42, 40, "Kohlu Cold Press Extraction Unit 8", "KOHLU 8 2 F1"),
            ("K9", 43, 40, "Kohlu Cold Press Extraction Unit 9", "KOHLU 9 2 F2"),
            ("K10", 44, 40, "Kohlu Cold Press Extraction Unit 10", "KOHLU 10 2 F3"),
            ("K11", 45, 40, "Kohlu Cold Press Extraction Unit 11", "KOHLU 11 2 F4"),
            ("K12", 46, 40, "Kohlu Cold Press Extraction Unit 12", "KOHLU 12 2 F5"),
        ]
    }
}

@router.get("/kohlu-detail")
def get_kohlu_detail(
    panel_num: int = Query(1, ge=1, le=2, description="Kohlu Panel Number (1 or 2)"),
    report_id: Optional[int] = Query(None, description="Report ID or None for combined view"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Returns telemetry and motor status for Kohlu MCC Panel 1 (K1-K6, Cols 34-39) or Panel 2 (K7-K12, Cols 41-46).
    Isolates Incomers (Col 33 AG and Col 40 AN) from individual motor totals per engineering specs.
    """
    cfg = KOHLU_MAPPING.get(panel_num)
    if not cfg:
        raise HTTPException(status_code=400, detail="Invalid Kohlu panel number")

    if report_id:
        reports = db.query(ReportFile).filter(ReportFile.id == report_id).all()
    else:
        q = db.query(ReportFile)
        reports = q.order_by(ReportFile.id.desc()).all()

    if not reports:
        return {
            "panel_num": panel_num,
            "panel_name": cfg["panel_name"],
            "incomer_col": cfg["incomer_col"],
            "incomer_name": cfg["incomer_name"],
            "incomer_total_kwh": 0.0,
            "total_kohlu_motor_kwh": 0.0,
            "overall_health_pct": 0.0,
            "is_empty": True,
            "motors": [
                {
                    "code": code,
                    "col_index": col,
                    "hp": hp,
                    "description": f"Kohlu Cold Press Unit {code}",
                    "full_load_kw": round(hp * 0.744, 2),
                    "load_pct": 0.0,
                    "status": "OFFLINE",
                    "status_label": "Awaiting Upload",
                    "min_kwh": 0.0,
                    "max_kwh": 0.0,
                    "avg_kwh": 0.0,
                    "sum_kwh": 0.0,
                    "total_kwh": 0.0,
                    "good_slots": 0,
                    "low_slots": 0,
                    "high_slots": 0,
                    "off_slots": 48,
                    "timeline": {"labels": [], "kwh": [], "colors": []},
                    "supervisory_alert": "Initial Setup: No SCADA report uploaded yet for this unit."
                } for code, col, hp, role, src in cfg["motors"]
            ]
        }

    report_ids = [r.id for r in reports]

    # Fetch Incomer readings (AG: Col 33 for Panel 1, AN: Col 40 for Panel 2)
    inc_readings = db.query(RawReading).filter(
        RawReading.report_file_id.in_(report_ids),
        RawReading.col_index == cfg["incomer_col"]
    ).order_by(RawReading.report_file_id.asc(), RawReading.interval_index.asc()).all()

    inc_total = sum(r.numeric_value or 0.0 for r in inc_readings)

    # Fetch 6 Kohlu Units
    motors_out = []
    total_kohlu_motor_kwh = 0.0
    total_kohlu_motor_validated_kwh = 0.0
    total_healthy_slots = 0
    total_active_slots = 0
    total_missing_slots = 0

    for code, col, hp, role, src_label in cfg["motors"]:
        readings = db.query(RawReading).filter(
            RawReading.report_file_id.in_(report_ids),
            RawReading.col_index == col
        ).order_by(RawReading.report_file_id.asc(), RawReading.interval_index.asc()).all()

        rated_15m = round((hp * settings.HP_TO_KW_FACTOR) / 4.0, 2)
        healthy_min = round(rated_15m * 0.50, 2)
        healthy_max = round(rated_15m * 0.80, 2)
        idle_min = round(rated_15m * 0.10, 2)
        idle_max = round(rated_15m * 0.40, 2)
        overload_threshold = healthy_max  # 80% overload-risk threshold, matching expeller motors

        timeline_labels = []
        timeline_values = []
        timeline_graph_values = []
        timeline_loads = []
        timeline_statuses = []

        h_count = 0
        normal_count = 0
        i_count = 0
        o_count = 0
        s_count = 0
        missing_count = 0
        clean_count = 0
        m_total_cleaned = 0.0
        m_total_raw = 0.0
        max_reading = 0.0
        has_spike = False
        spike_values = []

        for r in readings:
            lbl = format_time_12h(r.timestamp_str) if r.timestamp_str else str(r.interval_index)
            if r.numeric_value is None:
                missing_count += 1
                timeline_labels.append(lbl)
                timeline_values.append(None)
                timeline_graph_values.append(None)
                timeline_loads.append(None)
                timeline_statuses.append("NO_DATA")
                continue

            val = float(r.numeric_value)
            m_total_raw += val
            max_reading = max(max_reading, val)

            # Preserve the raw meter value; exclude spikes only from the
            # separate validated total. Never substitute an estimated value.
            is_spike = val > settings.EXTREME_SPIKE_THRESHOLD_KWH
            if is_spike:
                has_spike = True
                spike_values.append(val)
            else:
                m_total_cleaned += val
                clean_count += 1

            load_pct = round((val / rated_15m * 100.0), 1) if rated_15m > 0 else 0.0
            
            # Use the same 80% overload-risk threshold as the expeller motors.
            if is_spike:
                st = "ANOMALY"
            elif load_pct < 10.0:
                st = "STOPPED"
                s_count += 1
            elif load_pct > 80.0:
                st = "OVERLOAD"
                o_count += 1
            elif 50.0 <= load_pct <= 80.0:
                st = "HEALTHY"
                h_count += 1
            elif 10.0 <= load_pct < 40.0:
                st = "IDLE"
                i_count += 1
            else:
                st = "NORMAL"
                normal_count += 1

            timeline_labels.append(lbl)
            timeline_values.append(round(val, 2))
            timeline_graph_values.append(round(min(val, rated_15m * 1.25), 2) if is_spike else round(val, 2))
            timeline_loads.append(load_pct)
            timeline_statuses.append(st)

        total_kohlu_motor_kwh += m_total_raw
        total_kohlu_motor_validated_kwh += m_total_cleaned
        total_healthy_slots += h_count
        active_slots = h_count + normal_count + i_count + o_count
        total_active_slots += active_slots
        total_missing_slots += missing_count

        total_rated_capacity = clean_count * rated_15m
        avg_load = round((m_total_cleaned / total_rated_capacity * 100.0), 1) if (total_rated_capacity > 0) else 0.0

        # Summary statistics retain all numeric readings. The validated total
        # separately excludes flagged spikes and does not guess replacements.
        vals_raw = [round(float(r.numeric_value), 2) for r in readings if r.numeric_value is not None]
        val_min = min(vals_raw) if vals_raw else 0.0
        active_vals = [v for v in vals_raw if v > 0]
        active_min = min(active_vals) if active_vals else 0.0
        val_max = max(vals_raw) if vals_raw else 0.0
        val_avg = round(sum(vals_raw) / len(vals_raw), 2) if vals_raw else 0.0
        val_sum = round(m_total_raw, 2)

        # General status based on sustained average load & persistent overloads
        if not vals_raw:
            gen_status = "NO_DATA"
        elif has_spike and clean_count == 0:
            gen_status = "ANOMALY"
        elif m_total_cleaned == 0 and not has_spike:
            gen_status = "STOPPED"
        elif avg_load > 80.0:
            gen_status = "OVERLOAD"
        elif avg_load >= 50.0:
            gen_status = "HEALTHY"
        elif avg_load >= 40.0:
            gen_status = "NORMAL"
        else:
            gen_status = "IDLE"

        slot_word_high = "interval" if o_count == 1 else "intervals"
        slot_word_idle = "interval" if i_count == 1 else "intervals"

        if has_spike:
            alert = f"Telemetry anomaly: {len(spike_values)} reading(s) exceed {settings.EXTREME_SPIKE_THRESHOLD_KWH:g} kWh. Raw sum: {val_sum} kWh; validated sum excludes {sum(spike_values):.2f} kWh. No reading was replaced; verify the meter."
        elif missing_count and not vals_raw:
            alert = f"No SCADA readings are available for {missing_count} interval(s)."
        elif m_total_cleaned == 0:
            alert = "Offline: Unit inactive with 0 kWh recorded."
        elif gen_status == "OVERLOAD":
            alert = f"High Load: Sustained >80% overload risk in {o_count} {slot_word_high} (Peak: {round(max_reading, 2)} kWh). Check seed cake resistance & feed."
        elif gen_status == "HEALTHY":
            if o_count > 0:
                alert = f"Optimal: Steady at {avg_load}% avg load ({h_count} slots good, {o_count} {slot_word_high} peak up to {round(max_reading, 2)} kWh)."
            else:
                alert = f"Optimal: Steady continuous operation in 50%–80% target range (Avg: {avg_load}%)."
        elif gen_status == "NORMAL":
            alert = f"Normal: Operating at {avg_load}% avg load."
        else: # IDLE
            alert = f"Low Load: Operating below 40% in {i_count} {slot_word_idle} (Avg: {avg_load}%). Check seed feed hopper."

        motors_out.append({
            "code": code,
            "name": f"{code} ({hp} HP)",
            "source_name": src_label,
            "role": role,
            "col_index": col,
            "hp": hp,
            "kw": round(hp * settings.HP_TO_KW_FACTOR, 2),
            "rated_15m_kwh": rated_15m,
            "healthy_min_kwh": healthy_min,
            "healthy_max_kwh": healthy_max,
            "idle_min_kwh": idle_min,
            "idle_max_kwh": idle_max,
            "overload_threshold_kwh": overload_threshold,
            "overload_pct": 80,
            "avg_load_pct": avg_load,
            "raw_avg_load_pct": round((val_avg / rated_15m * 100.0), 1) if rated_15m > 0 else 0.0,
            "current_status": gen_status,
            "total_kwh": round(m_total_raw, 2),
            "validated_total_kwh": round(m_total_cleaned, 2),
            "min_kwh": val_min,
            "active_min_kwh": active_min,
            "max_kwh": val_max,
            "avg_kwh": val_avg,
            "sum_kwh": val_sum,
            "has_spike": has_spike,
            "healthy_count": h_count,
            "normal_count": normal_count,
            "idle_count": i_count,
            "overload_count": o_count,
            "stopped_count": s_count,
            "missing_count": missing_count,
            "spike_count": len(spike_values),
            "supervisory_alert": alert,
            "timeline": {
                "labels": timeline_labels,
                "values": timeline_values,
                "graph_values": timeline_graph_values,
                "load_pcts": timeline_loads,
                "statuses": timeline_statuses
            }
        })

    kohlu_health_score = round((total_healthy_slots / total_active_slots * 100.0), 1) if total_active_slots > 0 else 0.0

    return {
        "panel_num": panel_num,
        "panel_type": "KOHLU",
        "panel_name": cfg["panel_name"],
        "incomer_name": cfg["incomer_name"],
        "incomer_col": cfg["incomer_col"],
        "incomer_total_kwh": round(inc_total, 2),
        "motors_total_kwh": round(total_kohlu_motor_kwh, 2),
        "motors_validated_total_kwh": round(total_kohlu_motor_validated_kwh, 2),
        "health_score_pct": kohlu_health_score,
        "loss_kwh": round(inc_total - total_kohlu_motor_kwh, 2),
        "validated_loss_kwh": round(inc_total - total_kohlu_motor_validated_kwh, 2),
        "missing_count": total_missing_slots,
        "motors": motors_out
    }

@router.get("/all-kohlus-detail")
def get_all_kohlus_detail(
    report_id: Optional[int] = Query(None, description="Report ID or None for combined view"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns telemetry and motor status for both Kohlu Panels (all 12 Kohlu extraction units)."""
    results = []
    for p_num in (1, 2):
        try:
            detail = get_kohlu_detail(panel_num=p_num, report_id=report_id, db=db, current_user=current_user)
            results.append(detail)
        except Exception:
            continue
    return results

@router.get("/motors-by-rating")
def get_motors_by_rating(
    hp: Optional[int] = Query(None, description="Filter by HP rating (75, 60, 50, 40) or None for all"),
    motor_pos: Optional[str] = Query(None, description="Filter by motor position code (P1, P2, P3, P4, P5, or KOHLU)"),
    report_id: Optional[int] = Query(None, description="Report ID or None for combined view"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Returns all motors across Expellers (1-5) and Kohlus (Panels 1-2) filtered by HP rating or motor position.
    Allows comparing distinct motor drives (all P1 75HP, all P2 60HP, all P3 60HP, all P4 50HP, all P5 50HP, or all 12 Kohlus).
    """
    all_motors = []
    
    # 1. Fetch all expeller motors
    for exp_num in range(1, 6):
        try:
            exp_data = get_expeller_detail(expeller_num=exp_num, report_id=report_id, db=db, current_user=current_user)
            for m in exp_data.get("motors", []):
                m_copy = dict(m)
                m_copy["panel_type"] = "EXPELLER"
                m_copy["panel_num"] = exp_num
                m_copy["panel_name"] = exp_data.get("panel_name")
                all_motors.append(m_copy)
        except Exception:
            continue
            
    # 2. Fetch all kohlu motors
    for p_num in (1, 2):
        try:
            k_data = get_kohlu_detail(panel_num=p_num, report_id=report_id, db=db, current_user=current_user)
            for m in k_data.get("motors", []):
                m_copy = dict(m)
                m_copy["panel_type"] = "KOHLU"
                m_copy["panel_num"] = p_num
                m_copy["panel_name"] = k_data.get("panel_name")
                all_motors.append(m_copy)
        except Exception:
            continue
            
    if motor_pos:
        pos_clean = motor_pos.strip().upper()
        if pos_clean in ("P1", "P2", "P3", "P4", "P5"):
            filtered = [m for m in all_motors if m.get("code") == pos_clean and m.get("panel_type") == "EXPELLER"]
        elif pos_clean == "KOHLU":
            filtered = [m for m in all_motors if m.get("panel_type") == "KOHLU"]
        else:
            filtered = [m for m in all_motors if m.get("code") == pos_clean]
    elif hp is not None and hp > 0:
        if hp == 40:
            filtered = [m for m in all_motors if m.get("panel_type") == "KOHLU"]
        else:
            filtered = [m for m in all_motors if m.get("hp") == hp]
    else:
        filtered = all_motors
        
    return {
        "rating_hp": hp,
        "motor_pos": motor_pos,
        "total_matched": len(filtered),
        "motors": filtered
    }

@router.get("/raw-readings")
def get_raw_readings(
    report_id: int = Query(...),
    col_index: Optional[int] = Query(None),
    source_name: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(48, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = db.query(RawReading).filter(RawReading.report_file_id == report_id)
    if col_index:
        query = query.filter(RawReading.col_index == col_index)
    if source_name:
        query = query.filter(RawReading.source_name.ilike(f"%{source_name}%"))
        
    total_count = query.count()
    readings = query.order_by(RawReading.interval_index.asc(), RawReading.col_index.asc()).offset((page - 1) * page_size).limit(page_size).all()
    
    items = []
    for r in readings:
        items.append({
            "interval_index": r.interval_index,
            "timestamp_str": r.timestamp_str,
            "col_index": r.col_index,
            "source_name": r.source_name,
            "location": r.location,
            "raw_value_str": r.raw_value_str,
            "numeric_value": r.numeric_value,
            "cell_style": r.cell_style,
            "is_duplicate_col": r.is_duplicate_col
        })
        
    return {
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "readings": items
    }

def col_idx_to_excel_letter(n: int) -> str:
    res = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res

@router.get("/telemetry-matrix")
def get_telemetry_matrix(
    report_id: Optional[int] = Query(None),
    max_col: Optional[int] = Query(None, description="Max column index, e.g. 46 for AT (Core Machines) or None for all"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if not report_id:
        rep = db.query(ReportFile).order_by(ReportFile.id.asc()).first()
        if not rep:
            raise HTTPException(status_code=404, detail="No report files found")
        report_id = rep.id
    else:
        rep = db.query(ReportFile).filter(ReportFile.id == report_id).first()
        if not rep:
            raise HTTPException(status_code=404, detail="Report not found")

    # Fetch columns
    calc_query = db.query(ShiftCalculation).filter(ShiftCalculation.report_file_id == report_id)
    if max_col:
        calc_query = calc_query.filter(ShiftCalculation.col_index <= max_col)
    calcs = calc_query.order_by(ShiftCalculation.col_index.asc()).all()

    col_meta = {}
    columns_out = []
    for c in calcs:
        letter = col_idx_to_excel_letter(c.col_index)
        col_meta[c.col_index] = {
            "col_index": c.col_index,
            "excel_letter": letter,
            "source_name": c.source_name,
            "location": c.location,
            "motor_hp": c.motor_hp,
            "rated_15m_kwh": c.rated_15m_kwh,
            "calc_sum": c.calc_sum,
            "avg_load_pct": c.avg_load_pct
        }
        columns_out.append(col_meta[c.col_index])

    valid_col_indices = set(col_meta.keys())

    # Fetch raw readings
    readings = db.query(RawReading).filter(
        RawReading.report_file_id == report_id,
        RawReading.col_index.in_(valid_col_indices)
    ).order_by(RawReading.interval_index.asc(), RawReading.col_index.asc()).all()

    # Group by interval_index
    intervals_map = {}
    for r in readings:
        idx = r.interval_index
        if idx not in intervals_map:
            time_part = format_time_12h(r.timestamp_str) if r.timestamp_str else str(idx)
            intervals_map[idx] = {
                "interval_index": idx,
                "timestamp_str": format_timestamp_12h(r.timestamp_str) if r.timestamp_str else str(idx),
                "time_str": time_part,
                "readings": {}
            }
        
        val = r.numeric_value or 0.0
        cm = col_meta.get(r.col_index)
        rated = cm["rated_15m_kwh"] if cm else None
        
        load_pct = None
        status = "NORMAL"
        if rated and rated > 0:
            load_pct = round((val / rated * 100.0), 1)
            if load_pct < 10.0:
                status = "STOPPED"
            elif load_pct > 80.0:
                status = "OVERLOAD"
            elif 50.0 <= load_pct <= 80.0:
                status = "HEALTHY"
            elif 10.0 <= load_pct < 40.0:
                status = "IDLE"
            else:
                status = "NORMAL"
        elif val == 0.0:
            status = "STOPPED"

        intervals_map[idx]["readings"][str(r.col_index)] = {
            "val": val,
            "raw_str": r.raw_value_str,
            "style": r.cell_style or "normal",
            "load_pct": load_pct,
            "status": status
        }

    sorted_rows = [intervals_map[k] for k in sorted(intervals_map.keys())]

    return {
        "report_id": rep.id,
        "report_name": rep.report_name,
        "filename": rep.filename,
        "time_range": rep.time_range,
        "total_intervals": len(sorted_rows),
        "total_columns": len(columns_out),
        "columns": columns_out,
        "rows": sorted_rows
    }


@router.get("/shift-reports")
def get_shift_reports_data(
    report_id: Optional[int] = Query(None, description="Report ID for shift-wise Report 1 & Report 2"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Computes shift-wise Report 1 (Motor Running Status & Shift Energy) and
    Report 2 (Abnormal Motor Monitoring) strictly from the selected shift report.
    """
    if report_id:
        rep = db.query(ReportFile).filter(ReportFile.id == report_id).first()
    else:
        rep = db.query(ReportFile).order_by(ReportFile.id.desc()).first()

    if not rep:
        return {"is_empty": True}

    tr = rep.time_range or ""
    fn = rep.filename or ""
    if "07:00 to" in tr or "Day" in fn or "Shift_1" in fn:
        shift_type = "DAY"
        shift_label = "Day Shift"
        shift_window = "7:00 AM – 7:00 PM"
    else:
        shift_type = "NIGHT"
        shift_label = "Night Shift"
        shift_window = "7:00 PM – 7:00 AM"

    # Extract shift date display
    import re
    import datetime as dt_mod
    shift_date_str = None
    m_tr = re.search(r'(\d{2}/\d{2}/\d{4})', tr)
    if m_tr:
        shift_date_str = m_tr.group(1)
    elif rep.report_created_on:
        m_cr = re.search(r'(\d{2}/\d{2}/\d{4})', rep.report_created_on)
        if m_cr:
            shift_date_str = m_cr.group(1)
    if shift_date_str:
        try:
            shift_date_display = dt_mod.datetime.strptime(shift_date_str, "%d/%m/%Y").strftime("%d %b %Y")
        except Exception:
            shift_date_display = shift_date_str
    else:
        shift_date_display = "Plant Shift"

    # Resolve sibling shift report in the same batch (if Day & Night were both uploaded)
    meta = rep.metadata_json or {}
    batch_id = meta.get("batch_id")
    sibling_report = None
    if batch_id:
        candidates = (
            db.query(ReportFile.id, ReportFile.filename, ReportFile.time_range, ReportFile.metadata_json)
            .filter(ReportFile.id != rep.id)
            .order_by(ReportFile.id.desc())
            .all()
        )
        for cand in candidates:
            if (cand.metadata_json or {}).get("batch_id") == batch_id:
                sibling_report = cand
                break

    calcs = (
        db.query(ShiftCalculation.col_index, ShiftCalculation.calc_sum)
        .filter(ShiftCalculation.report_file_id == rep.id)
        .all()
    )
    calc_by_col = {c.col_index: c for c in calcs}

    def _col_sum(col_idx: int) -> float:
        c = calc_by_col.get(col_idx)
        return round(float(c.calc_sum or 0.0), 2) if c else 0.0

    # Total Shift Energy from Column BF (col_index = 58, MAIN INC 4 F1)
    total_shift_energy_kwh = _col_sum(58)
    # Seed Unloading & Office = Column BG (59) + Column BH (60)
    office_kwh = _col_sum(59)
    seed_unloading_kwh = _col_sum(60)
    seed_office_kwh = round(office_kwh + seed_unloading_kwh, 2)

    # Fetch 48-slot raw readings for all 37 motor columns
    kohlu_col_defs = [(i, f"K-{i}", c_idx) for i, c_idx in enumerate(list(range(34, 40)) + list(range(41, 47)), 1)]
    expeller_group_defs = [
        {
            "group_num": 1,
            "r1_detail": "75 HP Motors (5 Nos)",
            "r2_title": "Expeller – 75 HP",
            "hp": 75,
            "total_hp": 375,
            "max_abnormal": 3,
            "cols": [3, 9, 15, 21, 27],
        },
        {
            "group_num": 2,
            "r1_detail": "60 HP Motors (Set-1)",
            "r2_title": "60 HP – Group 1",
            "hp": 60,
            "total_hp": 300,
            "max_abnormal": 2,
            "cols": [4, 10, 16, 22, 28],
        },
        {
            "group_num": 3,
            "r1_detail": "60 HP Motors (Set-2)",
            "r2_title": "60 HP – Group 2",
            "hp": 60,
            "total_hp": 300,
            "max_abnormal": 2,
            "cols": [5, 11, 17, 23, 29],
        },
        {
            "group_num": 4,
            "r1_detail": "50 HP Motors (Set-1)",
            "r2_title": "50 HP – Group 1",
            "hp": 50,
            "total_hp": 250,
            "max_abnormal": 2,
            "cols": [6, 12, 18, 24, 30],  # Excludes duplicate col 31 (AE)
        },
        {
            "group_num": 5,
            "r1_detail": "50 HP Motors (Set-2)",
            "r2_title": "50 HP – Group 2",
            "hp": 50,
            "total_hp": 250,
            "max_abnormal": 2,
            "cols": [7, 13, 19, 25, 32],
        },
    ]

    all_motor_cols = [c_idx for _, _, c_idx in kohlu_col_defs]
    for grp in expeller_group_defs:
        all_motor_cols.extend(grp["cols"])

    raw_rows = (
        db.query(
            RawReading.col_index,
            RawReading.interval_index,
            RawReading.numeric_value,
            RawReading.timestamp_str,
        )
        .filter(
            RawReading.report_file_id == rep.id,
            RawReading.col_index.in_(all_motor_cols)
        )
        .order_by(RawReading.col_index.asc(), RawReading.interval_index.asc())
        .all()
    )
    readings_by_col = {}
    for rr in raw_rows:
        readings_by_col.setdefault(rr.col_index, []).append(rr)

    def _analyze_motor(col_idx: int, label: str, hp: int):
        c = calc_by_col.get(col_idx)
        shift_kwh = round(float(c.calc_sum or 0.0), 2) if c else 0.0
        is_running = shift_kwh > 0.0
        rated = settings.RATED_15MIN_KWH.get(hp, 7.44)

        slot_rows = readings_by_col.get(col_idx, [])
        slots_by_idx = {r.interval_index: r for r in slot_rows}
        pattern = []
        ol_slots = 0
        ul_slots = 0
        nz_vals = []

        for idx in range(48):
            r = slots_by_idx.get(idx)
            ts_12h = format_timestamp_12h(r.timestamp_str) if (r and r.timestamp_str) else ""
            val = r.numeric_value if (r and r.numeric_value is not None) else None
            if val is None or val <= 0.0:
                pattern.append({"idx": idx, "zone": "off", "val": 0.0, "pct": 0.0, "ts": ts_12h})
            else:
                nz_vals.append(val)
                pct = round((val / rated) * 100.0, 1) if rated > 0 else 0.0
                if pct >= 80.0:
                    zone = "overload"
                    ol_slots += 1
                elif pct >= 50.0:
                    zone = "healthy"
                elif pct >= 40.0:
                    zone = "low"
                else:
                    zone = "underload"
                    ul_slots += 1
                pattern.append({"idx": idx, "zone": zone, "val": round(val, 2), "pct": pct, "ts": ts_12h})

        avg_load_pct = round((sum(nz_vals) / len(nz_vals) / rated) * 100.0, 1) if (nz_vals and rated > 0) else 0.0

        # Abnormal Motor Criteria: >= 5 Overload/Underload slots or overall Avg Load >= 80% / < 40% (for running motors)
        is_abnormal = False
        abnormal_type = None
        if is_running:
            ol_qual = (ol_slots >= 5) or (avg_load_pct >= 80.0)
            ul_qual = (ul_slots >= 5) or (avg_load_pct < 40.0)
            if ol_qual or ul_qual:
                is_abnormal = True
                if ol_qual and ul_qual:
                    abnormal_type = "OVERLOAD" if ol_slots >= ul_slots else "UNDERLOAD"
                elif ol_qual:
                    abnormal_type = "OVERLOAD"
                else:
                    abnormal_type = "UNDERLOAD"

        return {
            "col_index": col_idx,
            "label": label,
            "hp": hp,
            "shift_kwh": shift_kwh,
            "is_running": is_running,
            "avg_load_pct": avg_load_pct,
            "ol_slots": ol_slots,
            "ul_slots": ul_slots,
            "is_abnormal": is_abnormal,
            "abnormal_type": abnormal_type,
            "pattern": pattern,
        }

    # Build Kohlu Line (12 Motors)
    kohlu_motors = [_analyze_motor(c_idx, label, 40) for _, label, c_idx in kohlu_col_defs]
    kohlu_running = sum(1 for m in kohlu_motors if m["is_running"])
    kohlu_stopped = 12 - kohlu_running
    kohlu_energy_kwh = round(sum(m["shift_kwh"] for m in kohlu_motors if m["is_running"]), 2)

    # Build Expeller Line (25 Motors across 5 Groups)
    expeller_groups_r1 = []
    expeller_all_motors = []
    for grp in expeller_group_defs:
        grp_motors = []
        for e_num, c_idx in enumerate(grp["cols"], 1):
            m_info = _analyze_motor(c_idx, f"M-{e_num}", grp["hp"])
            m_info["expeller_label"] = f"E-{e_num}"
            grp_motors.append(m_info)
            expeller_all_motors.append((grp, m_info))
        g_run = sum(1 for m in grp_motors if m["is_running"])
        g_stop = 5 - g_run
        g_kwh = round(sum(m["shift_kwh"] for m in grp_motors if m["is_running"]), 2)
        expeller_groups_r1.append({
            "group_num": grp["group_num"],
            "motor_detail": grp["r1_detail"],
            "hp": grp["hp"],
            "total_hp": grp["total_hp"],
            "running": g_run,
            "stopped": g_stop,
            "shift_energy_kwh": g_kwh,
            "motors": [
                {
                    "expeller": m["expeller_label"],
                    "is_running": m["is_running"],
                    "shift_kwh": m["shift_kwh"],
                }
                for m in grp_motors
            ]
        })

    expeller_running = sum(g["running"] for g in expeller_groups_r1)
    expeller_stopped = 25 - expeller_running
    expeller_energy_kwh = round(sum(g["shift_energy_kwh"] for g in expeller_groups_r1), 2)

    total_motors = 37
    total_running = kohlu_running + expeller_running
    total_stopped = total_motors - total_running

    # Plant Conveyors & Pumps = Total Shift Energy (BF) - Kohlu Line - Expeller Line - Seed Unloading & Office (BG + BH)
    conveyors_pumps_kwh = round(total_shift_energy_kwh - kohlu_energy_kwh - expeller_energy_kwh - seed_office_kwh, 2)

    def _pct(part: float) -> float:
        return round((part / total_shift_energy_kwh) * 100.0, 1) if total_shift_energy_kwh > 0 else 0.0

    # Build Report 2: Abnormal Motor Monitoring
    all_37_motors = [("Kolu Line", 12, 2, m) for m in kohlu_motors]
    for grp, m in expeller_all_motors:
        all_37_motors.append((grp["r2_title"], 5, grp["max_abnormal"], m))

    total_abnormal = sum(1 for _, _, _, m in all_37_motors if m["is_abnormal"])
    total_overload_motors = sum(1 for _, _, _, m in all_37_motors if m["abnormal_type"] == "OVERLOAD")
    total_underload_motors = sum(1 for _, _, _, m in all_37_motors if m["abnormal_type"] == "UNDERLOAD")

    r2_groups = []
    # 1. Kohlu Line
    kohlu_abn = [m for m in kohlu_motors if m["is_abnormal"]]
    kohlu_abn_sorted = sorted(kohlu_abn, key=lambda x: (max(x["ol_slots"], x["ul_slots"]), x["shift_kwh"]), reverse=True)
    r2_groups.append({
        "group_title": "Kolu Line",
        "total_motors": 12,
        "max_abnormal": 2,
        "total_abnormal_in_group": len(kohlu_abn_sorted),
        "motors": kohlu_abn_sorted[:2],
        "all_motors": kohlu_abn_sorted,
        "all_group_motors": kohlu_motors,
    })

    # 2. Five Expeller Groups
    for grp in expeller_group_defs:
        grp_all = [m for g_ref, m in expeller_all_motors if g_ref["group_num"] == grp["group_num"]]
        grp_abn = [m for m in grp_all if m["is_abnormal"]]
        grp_abn_sorted = sorted(grp_abn, key=lambda x: (max(x["ol_slots"], x["ul_slots"]), x["shift_kwh"]), reverse=True)
        r2_groups.append({
            "group_title": grp["r2_title"],
            "total_motors": 5,
            "max_abnormal": grp["max_abnormal"],
            "total_abnormal_in_group": len(grp_abn_sorted),
            "motors": grp_abn_sorted[:grp["max_abnormal"]],
            "all_motors": grp_abn_sorted,
            "all_group_motors": grp_all,
        })

    return {
        "is_empty": False,
        "report_id": rep.id,
        "filename": rep.filename,
        "shift_type": shift_type,
        "shift_label": shift_label,
        "shift_window": shift_window,
        "shift_date_display": shift_date_display,
        "time_range": tr,
        "created_on": rep.report_created_on or "",
        "sibling_report": {
            "report_id": sibling_report.id,
            "shift_type": "DAY" if ("07:00 to" in (sibling_report.time_range or "") or "Day" in (sibling_report.filename or "") or "Shift_1" in (sibling_report.filename or "")) else "NIGHT",
            "filename": sibling_report.filename,
        } if sibling_report else None,
        "report1": {
            "plant_summary": {
                "total_motors": total_motors,
                "running": total_running,
                "stopped": total_stopped,
                "total_shift_energy_kwh": total_shift_energy_kwh,
            },
            "energy_breakup": {
                "kohlu_line": {"kwh": kohlu_energy_kwh, "pct": _pct(kohlu_energy_kwh)},
                "expeller_line": {"kwh": expeller_energy_kwh, "pct": _pct(expeller_energy_kwh)},
                "seed_unloading_office": {
                    "kwh": seed_office_kwh,
                    "pct": _pct(seed_office_kwh),
                    "office_kwh": office_kwh,
                    "seed_kwh": seed_unloading_kwh,
                },
                "plant_conveyors_pumps": {"kwh": conveyors_pumps_kwh, "pct": _pct(conveyors_pumps_kwh)},
                "total": {"kwh": total_shift_energy_kwh, "pct": 100.0 if total_shift_energy_kwh > 0 else 0.0},
            },
            "kohlu_line": {
                "total": 12,
                "running": kohlu_running,
                "stopped": kohlu_stopped,
                "shift_energy_kwh": kohlu_energy_kwh,
                "motors": [
                    {
                        "label": m["label"],
                        "hp": 40,
                        "is_running": m["is_running"],
                        "shift_kwh": m["shift_kwh"],
                    }
                    for m in kohlu_motors
                ],
            },
            "expeller_line": {
                "total": 25,
                "running": expeller_running,
                "stopped": expeller_stopped,
                "shift_energy_kwh": expeller_energy_kwh,
                "groups": expeller_groups_r1,
            },
        },
        "report2": {
            "summary": {
                "abnormal_count": total_abnormal,
                "total_motors": total_motors,
                "overload_count": total_overload_motors,
                "underload_count": total_underload_motors,
            },
            "groups": r2_groups,
        },
    }


