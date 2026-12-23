"""Read one instrumented client build with the Cinch base already available."""

from collections import Counter
import re

from compare import require


def microseconds(seconds):
    return round(float(seconds) * 1_000_000)


def parse_trace(log):
    # The driver, module checker and declaration checker have separate origins.
    # A declaration can enter another declaration while resolving dependencies.
    phases = {}
    starts = {}
    totals = {"modules": Counter(), "declarations": Counter()}
    for line in log.splitlines():
        if line.startswith("cinch.driver.phase "):
            match = re.fullmatch(r"cinch\.driver\.phase (\S+) elapsed_seconds=([\d.]+)"
                                 r" rss_mib=([\d.]+) hwm_mib=([\d.]+)", line)
            require(match, "Missing driver time or memory")
            name, elapsed, rss, hwm = match.groups()
            require(name not in phases, "Expected a single warm driver trace")
            phases[name] = dict(us=microseconds(elapsed), rss_mib=float(rss), hwm_mib=float(hwm))
        match = re.fullmatch(r"cinch\.checker\.phase scope=(prepare|declaration) "
                             r"phase=(source_body|body)\.(begin|end) module=(.+) elapsed_seconds=([\d.]+)", line)
        if not match:
            continue
        scope, body, event, name, elapsed = match.groups()
        key = scope, body, name
        stamp = microseconds(elapsed)
        if event == "begin":
            starts.setdefault(key, []).append(stamp)
        else:
            require(starts.get(key), "Unmatched checker end")
            duration = stamp - starts[key].pop()
            require(duration >= 0, "Checker clock reversed")
            category = "modules" if scope == "prepare" else "declarations"
            totals[category][name] += duration

    require(not any(starts.values()), "Missing checker end")
    require("driver.begin" in phases and "codegen.end" in phases, "Incomplete driver trace")
    require(all(totals.values()), "Missing checker timings")
    return dict(driver=phases, **{
        category: dict(distinct=len(times), top_us=dict(times.most_common(10)))
        for category, times in totals.items()
    })
