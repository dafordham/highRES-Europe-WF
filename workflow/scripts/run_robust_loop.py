"""wrapper for the run_robust_loop rule, runs pathway_step.py on one milestone

used instead of run_gams when robust.enabled is on in the config.
writes the final results.gdx to the same place run_gams would, so the ledger
rule doesn't need to change.
the whole milestone runs in one SLURM job, progress is in <milestone>/robust.log
"""

import pathlib
import subprocess
import sys

from gams_args import gams_settings

p = snakemake.params
w = snakemake.wildcards

horizon = pathlib.Path(p.horizonpath)
work = horizon / "robust"

# pathway_step.py reads the GAMS settings from this file, one per line.
# written next to robust.log, so it stays as a record of the run
settings_file = horizon / "gams_settings.txt"
settings_file.write_text("\n".join(gams_settings(p, w)))

cmd = [
    sys.executable, str(pathlib.Path(p.scriptsdir) / "pathway_step.py"),
    "--model-dir", str(horizon),
    "--work", str(work),
    "--c2e", str(pathlib.Path(p.c2e).resolve()),
    "--milestone", w.horizon,
    "--weather-years=" + ",".join(str(y) for y in p.weather_years),
    "--electrification", w.electrification,
    "--turbine", p.turbine,
    "--af", ",".join(f"{t}={f}" for t, f in p.af.items()),
    "--date-range", *p.date_range,
    "--tolerance", str(p.tolerance),
    "--max-iter", str(p.max_iter),
    "--gams", str(p.gamspath),
    "--code", str(p.sharedcodepath),
    "--gams-settings", str(settings_file),
    "--results-to", str(snakemake.output.modelresults),
]

# print pathway_step's output and write it to the log as it comes
with open(snakemake.log[0], "a") as log:
    log.write("\n$ " + " ".join(cmd) + "\n")
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    for line in process.stdout:
        print(line, end="", flush=True)
        log.write(line)
        log.flush()
    returncode = process.wait()

if returncode != 0:
    raise RuntimeError(
        f"the robust loop stopped with code {returncode}. The reason is at the "
        f"end of {snakemake.log[0]}. Rerunning starts the milestone again."
    )
