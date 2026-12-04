# Climate-robust pathways

With `robust.enabled: true`, each milestone is solved by a loop instead of one
expansion:

1. Dispatch the fleet against every C2E weather year in `robust.weather_years`
   (relative to the milestone), minimising energy not served (ENS).
2. Expand at least cost on the weather year with the largest ENS share of its
   demand.
3. Repeat, keeping what was built, until every weather year is within the
   tolerance.

The first expansion always happens. Each value in `robust.tolerances` is a
separate pathway (folder `tol<value>`), as is each speed in
`c2e_dem_elec_scenarios` (folder `<speed>`). The loop needs `c2e_data: True`.
Example config: `config/config_robust_fox.yaml`. Not in the data package, in
`resources/`: `gen_database.csv`, `highres_technoeconomic_database.ods` (with
the `sunset` column) and `highres_scenarios.xls`.

On SLURM, start Snakemake in `screen` on an interactive node, not a login node:

```bash
snakemake --configfile config/config_robust_fox.yaml my_paths.yaml --rerun-incomplete \
  --executor slurm --default-resources slurm_account=<account> runtime=12h \
  --keep-going --latency-wait 30 -j 20 -c 54 --rerun-triggers mtime
```

`my_paths.yaml` holds your `paths:` block. `-c` must be at least
`robust.cores`. Each milestone is one SLURM job, logged in
`<milestone>/robust.log`. If anything dies, run the same command again.
