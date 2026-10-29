import subprocess

from gams_args import gams_settings

# TODO - test on linux

# [cl] The settings live in gams_args.py, shared with run_robust_loop.py, so a
# milestone solved by the robust loop uses exactly the settings of this rule.
args = [
    snakemake.params.gamspath + "gams",
    snakemake.params.sharedcodepath / "highres.gms",
    *gams_settings(snakemake.params, snakemake.wildcards),
]

process = subprocess.Popen(
    args,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    cwd=snakemake.params.horizonpath,
)

# Below writes gams output to terminal in realtime and log

with open(snakemake.log[1], "w") as f:
    while True:
        line = process.stdout.readline()

        if not line and process.poll() is not None:
            break
        print(line.decode(), end="")
        f.write(line.decode())

# [cl] a GAMS error doesn't raise by itself, snakemake would only say
# "message: None". say where to look
returncode = process.wait()
if returncode != 0:
    raise RuntimeError(f"GAMS exited with code {returncode}, see {snakemake.log[1]}")
