"""runs one milestone of the pathway through the robust loop

called by the run_robust_loop rule, once per milestone, all in one SLURM job.

1. starting fleet = the milestone's inputs: existing capacity after
   retirement (fleet_from_inputs in GAMS)
2. rank: dispatch that fleet against every realisation at the same time,
   minimising ENS
3. least-cost expansion on the worst one. the first time always, even
   when everything already clears. new capacity can't go below what earlier
   expansions built
4. rank again. if every realisation's ENS share is under the tolerance, stop,
   otherwise back to 3. tolerance 1 = expand once on the worst and stop

expansions have to be optimal. A dispatch is also allowed to end at status 7
(feasible but not proven optimal), and its ENS is then an upper bound on the
minimum: if it's under the tolerance, then that's enough to say it clears.

the work dir is emptied at the start, so a rerun redoes the whole milestone.

the realisations are C2E weather years around the milestone, see
c2e_realisation.py.

Usage:
    python3 pathway_step.py --model-dir <milestone dir> --work <output dir> \
        --c2e <C2E dir> --milestone 2030 --weather-years=-4,-3,...,4 \
        --electrification linear --turbine SWT120_3600 \
        --af Windonshore=0.95,... --date-range 01-01 12-31 \
        --tolerance 0.01 --gams-settings <txt> \
        --results-to <results.gdx> --gams <GAMS dir> --code <highres.gms dir> \
        [--max-iter 5]
    normally run_robust_loop.py fills all of these in
"""

import argparse
import csv
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import c2e_realisation
from caps2dd import read_gdx

HERE = Path(__file__).resolve().parent

# model statuses we accept: 1 optimal, 2 locally optimal, 8 integer.
# 7 is ok for a dispatch too, its ENS is then an upper bound, see judge()
OK_MODELSTAT = {1, 2, 8}
FEASIBLE_MODELSTAT = 7

# files in a milestone dir that aren't inputs, so they're not copied
# into the solve dirs
RESULT_FILES = ("results.gdx", "results.db", "results.db.compressed",
                "highres.lst", "highres.log", "solve.log", "robust.log",
                "capacity_ledger.csv", "gams_settings.txt")

# the numbers we read back from each solve
SCALARS = ["o_modelstat", "o_ens_total", "o_ens_share"]

# longest solve dir path GAMS can handle. past it, GAMS can't load CPLEX
MAX_PATH = 210


# print straight away, so the log is up to date while the job runs
def say(*a):
    print(*a, flush=True)


def script(name, *args):
    """run another script in this folder, stop with its output if it fails"""
    cmd = [sys.executable, str(HERE / name), *map(str, args)]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        sys.exit(f"{name} failed:\n{r.stdout.decode()}\n{r.stderr.decode()}")


def setting(settings, name, default):
    """value of one --name=value GAMS setting"""
    for s in settings:
        if s.startswith(f"--{name}="):
            return s.split("=", 1)[1]
    return default


def copy_inputs(src, dst):
    """copy a milestone's input files into a solve dir"""
    dst.mkdir(parents=True, exist_ok=True)
    for f in Path(src).iterdir():
        if f.is_file() and f.name not in RESULT_FILES:
            shutil.copy2(f, dst / f.name)


def solve(d, extra, settings, args):
    """one GAMS solve in dir d. returns the scalars it wrote to results.gdx,
    empty if there's no gdx, and how long it took"""
    t0 = time.time()
    cmd = [f"{args.gams}/gams", f"{args.code}/highres.gms", *settings, *extra, "lo=2"]
    with open(d / "solve.log", "w") as log:
        subprocess.run(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT)
    s = {}
    if (d / "results.gdx").is_file():
        m = read_gdx(d / "results.gdx", SCALARS, args.gams)
        # a scalar that is zero has no record, so toValue gives None
        s = {n: m[n].toValue() or 0.0 for n in m.listSymbols()}
    return s, time.time() - t0


def judge(s, what, path, dispatch=False):
    """can we use this result, and why. an expansion has to be optimal, a
    dispatch can be feasible"""
    stat = s.get("o_modelstat")
    if stat is None:
        sys.exit(f"{what}: no model status in the results. Look at {path / 'highres.log'}")
    stat = int(stat)
    if stat in OK_MODELSTAT:
        return "optimal"
    if stat == FEASIBLE_MODELSTAT and dispatch:
        return "upper bound"
    hint = ""
    # 4 = infeasible. only then is there a conflict for iis to find
    if stat == 4:
        hint = ("\n  Infeasible: `iis 1` in cplex.opt names the conflicting "
                "constraints.")
        if not dispatch:
            hint += ("\n  An infeasible expansion means this realisation "
                     "cannot be served within the limits of the inputs.")
    sys.exit(f"{what}: status {stat}, not usable.{hint}\n  Look at "
             f"{path / 'highres.lst'}.")


def build_realisations(args, settings, work):
    """an input dir per C2E weather year: the milestone's inputs with that
    year's demand and solar and wind written over them"""
    weather_yr = setting(settings, "weather_yr", "2010")
    dem_yr = setting(settings, "dem_yr", weather_yr)
    esys = setting(settings, "esys_scen", "BASE")
    af = {t: float(f) for t, f in (item.split("=") for item in args.af.split(","))}
    out, kept = {}, []
    for offset in args.weather_years.split(","):
        year = args.milestone + int(offset)
        d = work / "realisations" / f"wy{year}"
        copy_inputs(args.model_dir, d)
        kept = c2e_realisation.write(
            d, args.c2e, args.milestone, year, args.electrification,
            args.turbine, af,
            args.date_range, f"{esys}_demand_{dem_yr}.dd",
            f"vre_{weather_yr}_.gdx", args.gams)
        out[f"wy{year}"] = d
    if kept:
        say(f"not in C2E, kept from the milestone: {', '.join(kept)}")
    return out


def start_fleet(args, settings, work):
    """starting fleet from the milestone's inputs, written to a .dd"""
    d = work / "start"
    copy_inputs(args.model_dir, d)
    solve(d, ["--fleet_from_inputs=ON"], settings, args)
    if not (d / "results.gdx").is_file():
        sys.exit(f"fleet_from_inputs wrote no results. Look at {d / 'highres.log'}")
    fleet_dd = work / "fleet_start.dd"
    script("caps2dd.py", "--from", d / "results.gdx", "--to", fleet_dd, "--gams", args.gams)
    return fleet_dd


def rank(realisations, fleet_dd, work, settings, args, iteration):
    """dispatch the fixed fleet against each realisation, minimising ENS,
    all at the same time"""
    def one(item):
        name, src = item
        d = work / f"iter{iteration}" / name
        copy_inputs(src, d)
        shutil.copy2(fleet_dd, d / "fixed_caps.dd")
        s, wall = solve(d, ["--ens_obj=ON", "--fix_fleet=fixed_caps"], settings, args)
        proof = judge(s, f"iteration {iteration}, {name}", d, dispatch=True)
        return name, {"dir": d, "src": src, "wall": wall, "share": s["o_ens_share"],
                      "ens": s["o_ens_total"], "modelstat": int(s["o_modelstat"]),
                      "proof": proof}

    # the realisations run side by side, as threads in this milestone's job
    with ThreadPoolExecutor(max_workers=len(realisations)) as pool:
        return dict(pool.map(one, realisations.items()))


def expand(worst, fleet_dd, work, settings, args, iteration):
    """least-cost expansion on the worst realisation, new capacity can only
    go up from what's already built"""
    d = work / f"iter{iteration}" / "expansion"
    copy_inputs(worst["src"], d)
    shutil.copy2(fleet_dd, d / "fixed_caps.dd")
    s, wall = solve(d, ["--fleet_floor=fixed_caps"], settings, args)
    judge(s, f"iteration {iteration}, expansion", d)
    new_dd = work / f"iter{iteration}" / "fleet_after.dd"
    script("caps2dd.py", "--from", d / "results.gdx", "--to", new_dd, "--gams", args.gams)
    return d, new_dd, wall


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model-dir", required=True, type=Path,
                    help="the milestone's built model directory")
    ap.add_argument("--work", required=True, type=Path,
                    help="output directory, emptied at the start")
    ap.add_argument("--c2e", required=True, type=Path, help="C2E data directory")
    ap.add_argument("--milestone", required=True, type=int, help="milestone year")
    ap.add_argument("--weather-years", required=True,
                    help="C2E weather years relative to the milestone, comma "
                         "separated. Give it as --weather-years=-4,...")
    ap.add_argument("--electrification", required=True, help="slow, linear or fast")
    ap.add_argument("--turbine", required=True, help="C2E wind turbine, e.g. SWT120_3600")
    ap.add_argument("--af", required=True,
                    help="availability factors, e.g. Windonshore=0.95,Windoffshore=0.95")
    ap.add_argument("--date-range", required=True, nargs=2, help="MM-DD MM-DD")
    ap.add_argument("--tolerance", required=True, type=float,
                    help="ENS share of each realisation's own demand")
    ap.add_argument("--max-iter", type=int, default=5)
    ap.add_argument("--gams-settings", required=True,
                    help="text file, one GAMS setting per line, written by the rule")
    ap.add_argument("--results-to", required=True, help="copy the final results.gdx here")
    ap.add_argument("--gams", required=True, help="GAMS system directory")
    ap.add_argument("--code", required=True, help="GAMS model directory")
    args = ap.parse_args()

    settings = Path(args.gams_settings).read_text().splitlines()
    work = args.work.resolve()
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    # one forced expansion plus the rank after it
    if args.max_iter < 2:
        sys.exit("--max-iter has to be at least 2: the first expansion always "
                 "happens, and the rank after it checks the result")

    say(f"milestone {args.model_dir}, tolerance {args.tolerance:.1%}")
    fleet_dd = start_fleet(args, settings, work)
    realisations = build_realisations(args, settings, work)
    say(f"realisations: {', '.join(realisations)}\n")

    # check the solve dirs won't be too long for GAMS, see MAX_PATH
    longest = max(len(str(work / f"iter{args.max_iter}" / n)) for n in [*realisations, "expansion"])
    if longest > MAX_PATH:
        sys.exit(f"solve directories would be up to {longest} characters long, over "
                 f"{MAX_PATH}, and GAMS then fails to load CPLEX. Use a shorter "
                 f"results path or shorter realisation names.")

    # the loop: rank, expand on the worst. from the second rank on, stop
    # when all clear
    log, previous_worst, final_dir = [], None, None
    for iteration in range(1, args.max_iter + 1):
        res = rank(realisations, fleet_dd, work, settings, args, iteration)
        ranked = sorted(res.items(), key=lambda kv: kv[1]["share"], reverse=True)

        say(f"iteration {iteration}: rank")
        for name, r in ranked:
            flag = "over" if r["share"] > args.tolerance else "ok"
            if r["proof"] != "optimal":
                flag += ", " + r["proof"]
            say(f"  {name:<10} share {r['share']:>9.4%}  ENS {r['ens']:>12,.1f} GWh"
                f"  {r['wall']:>8.0f}s  [{flag}]")
            log.append({"iteration": iteration, "realisation": name,
                        "share": r["share"], "ens_gwh": r["ens"],
                        "modelstat": r["modelstat"], "proof": r["proof"],
                        "wall_s": round(r["wall"], 1)})

        worst_name, worst = ranked[0]
        if iteration > 1 and worst["share"] <= args.tolerance:
            say(f"\nall realisations within tolerance at iteration {iteration}")
            break

        # sanity check: more capacity can't make ENS go up
        if previous_worst is not None and worst["share"] > previous_worst + 1e-9:
            sys.exit(f"\nworst share rose from {previous_worst:.4%} to "
                     f"{worst['share']:.4%} after an expansion. Capacity only "
                     f"increases, so ENS cannot rise: the floors or the fleet are wrong.")
        previous_worst = worst["share"]

        if iteration == args.max_iter:
            final_dir = None
            say(f"\nhit --max-iter {args.max_iter}, {worst_name} still at {worst['share']:.4%}")
            break

        say(f"  expanding on {worst_name}")
        final_dir, fleet_dd, wall = expand(worst, fleet_dd, work, settings, args, iteration)
        say(f"  expansion solved in {wall:.0f}s\n")

    # save every rank's results
    with open(work / "iterations.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(log[0].keys()))
        w.writeheader()
        w.writerows(log)

    # hand the final results.gdx to the workflow, where the ledger reads it
    if final_dir is None:
        sys.exit("not converged: nothing delivered, so the pathway stops here")
    shutil.copy2(final_dir / "results.gdx", args.results_to)
    say(f"delivered {final_dir / 'results.gdx'}")


if __name__ == "__main__":
    main()
