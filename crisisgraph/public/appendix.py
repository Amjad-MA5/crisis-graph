"""Markdown appendix with public grid & market context, separately dated. Only added on request."""
from __future__ import annotations


def appendix_lines(pub: dict) -> list[str]:
    if not pub or pub.get("mode") == "off":
        return ["## Appendix — public market context", "- Not configured."]
    tag = " (Synthetic example)" if pub.get("synthetic") else ""
    md = ["## Appendix — public market context" + tag,
          f"*Public clock: {pub['clock']} (Europe/Brussels). Separate from the exercise: these figures are not "
          f"exercise evidence and changed no exercise fact. Source: Elia Open Data (Elia Transmission Belgium SA), "
          f"Elia Open Data Licence.*"]
    b = pub.get("bids")
    if b and b.get("groups"):
        md.append(f"- **Downward balancing bids {b['label']}** ({b['coverage']}):")
        for g in b["groups"]:
            vol = f"{g['offered_mw']:.0f} MW offered" if g.get("offered_mw") is not None else "total withheld (partial coverage)"
            pr = (f", bid prices {g['price_min']:.2f} to {g['price_max']:.2f} €/MWh"
                  if g.get("price_min") is not None else "")
            md.append(f"  - {g['product']} ({g['availability']}): {g['bids']} bids, {vol}{pr}")
    f = pub.get("flows")
    if f and f.get("rows"):
        md.append(f"- **Physical flows {f['label']}** (positive = Belgium exports):")
        for r in f["rows"]:
            if r["value_mw"] is None:
                last = r.get("last_known")
                md.append(f"  - {r['country']}: no observation for this interval"
                          + (f" (last known {last['value']:.0f} MW at {last['interval_start'][11:16]} UTC)" if last else ""))
            else:
                md.append(f"  - {r['country']}: {r['direction']} {r['mw_abs']:.0f} MW"
                          + (f" (change {r['change_mw']:+.0f} MW)" if r.get("change_mw") is not None else ""))
    if pub.get("imbalance_price"):
        p = pub["imbalance_price"]
        md.append(f"- **Indicative imbalance price**: {p['value']:.2f} €/MWh at {p['minute']} ({p['quality']}; non-validated).")
    if pub.get("system"):
        s = pub["system"]
        md.append(f"- **System imbalance / ACE**: {s['system_imbalance_mw']:.0f} MW / "
                  f"{s['ace_mw']:.0f} MW at {s['time']} ({s['quality']}).")
    if pub.get("frequency"):
        q = pub["frequency"]
        md.append(f"- **Frequency**: {q['value_hz']:.3f} Hz measured {q['measured']} ({q['age']} old; 50 Hz nominal).")
    md.append("- Sources: " + "; ".join(f"{s['id']} {s['state']}" for s in pub.get("sources", {}).values()))
    return md
