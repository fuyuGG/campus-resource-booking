from collections import Counter


def report_charts(report):
    """Return one dataset for each chart and its accessible data table."""
    upcoming = report["upcoming"]
    unit = "Booked places" if upcoming else "Valid bookings"
    t = report["totals"]
    charts = []

    def chart(title, kind, labels, series, note="", empty="No data in this period."):
        charts.append(dict(title=title, kind=kind, labels=list(labels),
                           series=[dict(name=name, values=list(values)) for name, values in series],
                           note=note, empty=empty))

    def split(title, labels, counts, note):
        chart(title, "doughnut", labels if sum(counts) else [], [("Count", counts)], note)

    def distribution(title, kind, pairs, unit, note=""):
        chart(title, kind, [k for k, _ in pairs], [(unit, [n for _, n in pairs])], note)

    utilisation = f'{t["utilisation"]:.2f}% of {t["places"]} open places reserved.' if t["places"] else "No open places."
    split("Current booking rate" if upcoming else "Place utilisation", ["Reserved", "Unreserved"], [t["used"], t["places"]-t["used"]], utilisation)
    count = t["cancelled"] + t["valid"]
    cancellation = f'{t["cancellation_rate"]:.2f}% of {count} retained bookings cancelled.' if count else "No retained bookings."
    split("Cancellation rate", ["Cancelled", "Valid"], [t["cancelled"], t["valid"]], cancellation)
    split("Published slots", ["Open", "Teaching", "Closed"], [t["opened"], t["teaching"], t["closed"]],
          "Counts of published slots in the selected period.")
    split("Open-slot pressure", ["Full", "Below 25%", "Other open slots"],
          [t["full"], t["under"], t["opened"]-t["full"]-t["under"]], "One observation per open slot.")
    if report["resource"]:
        chart("Resource demand", "bar", [], [], empty="Not applicable for one resource. This chart compares resources.")
    else:
        demand = [(name, n) for name, n in report["popular"] if n or not upcoming]
        distribution("Resource demand", "bar", demand, unit)
    def peak_note(labels):
        return "Peak: " + ", ".join(labels) + "." if labels else "No valid bookings in this period."

    distribution("Demand by time slot", "line", report["templates"], unit, peak_note(report["peak_templates"]))
    days = [d for d, _ in report["busy"]]
    opened = report["daily_open"]
    chart("Demand by date", "line", [d if opened[d] else d+" · Not open" for d in days],
          [(unit,[n for _,n in report["busy"]]),
           ("Open, unreserved",[opened[d]-n for d,n in report["busy"]]),
           ("Unavailable published places",[report["daily_closed"][d] for d in days])],
          "Unpublished slots have no recorded capacity. Teaching and closed slots count as unavailable.")
    charts[-1]["detail"] = dict(name="Total open places",values=[opened[d] for d in days])
    distribution("Cancellations by date", "line", report["cancellations"], "Cancelled bookings",
                 "Grouped by the scheduled date of the cancelled booking.")
    groups = report["programmes"]
    chart("Student programmes", "pie", [g["name"] for g in groups],
          [(unit, [g["bookings"] for g in groups])],
          "Share of student bookings by programme at the time of booking.",
          "Breakdown withheld because a group has fewer than five distinct students." if report["suppressed"]
          else "No student bookings in this period.")
    if groups:
        charts[-1]["detail"] = dict(name="Distinct students", values=[g["people"] for g in groups])
    flags = {}
    for _, _, code, _, _, flag in report["flags"]:
        flags.setdefault(code, Counter())[flag] += 1
    labels = sorted(flags)
    chart("Capacity flags by resource", "bar", labels,
          [(flag, [flags[k][flag] for k in labels]) for flag in ("Full", "Under 25%")],
          "Number of slots meeting each threshold.", "No slots met either threshold.")
    charts[-1]["detail"] = dict(name="Total open slots",values=[report["open_slots"][k] for k in labels])
    charts[-1]["flag_rows"] = report["flags"]
    if not upcoming:
        return charts
    weeks = report["weeks"]
    chart("Weekly trend", "line", weeks,
          [("Upcoming booked", [v[0] for v in weeks.values()]), ("Already cancelled", [v[1] for v in weeks.values()])],
          "Week commencing Monday. Both series use the scheduled start of a future slot. Counts reflect the current booking status.")
    return charts
