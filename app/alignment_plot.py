"""Display stored curves on a shared depth and amplitude scale."""


def alignment_chart(reference, target, ref_step, run, anomalies):
    rx, ry = reference
    tx, ty = target
    shift = run["shift_m"] or 0
    top = min(rx[0], tx[0], tx[0] + shift)
    bottom = max(rx[-1], tx[-1], tx[-1] + shift)
    low = min(min(ry), min(ty))
    high = max(max(ry), max(ty))

    def y(depth):
        return 20 + 420 * (depth - top) / (bottom - top or 1)

    def path(depths, values, step, offset=0):
        points = []
        last = None
        for depth, value in zip(depths, values):
            move = "M" if last is None or depth - last > 1.5 * step else "L"
            x = 70 + 250 * (value - low) / (high - low or 1)
            points.append(f"{move}{x:.2f},{y(depth + offset):.2f}")
            last = depth
        return " ".join(points)

    bands = [(a["depth_from"], a["depth_to"]) for a in anomalies
             if run["ref_curve"] in a["curve"].split("~")]
    panels = []
    for title, offset in [("До коррекции", shift), ("После коррекции", 0)]:
        panels.append(dict(title=title, path=path(tx, ty, run["step_m"], offset),
                           bands=[(y(a + offset), max(2, y(b) - y(a))) for a, b in bands]))
    ticks = [(y(d), d) for d in [top + (bottom - top) * i / 4 for i in range(5)]]
    return dict(reference=path(rx, ry, ref_step), panels=panels, ticks=ticks, low=low, high=high)
