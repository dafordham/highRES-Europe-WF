# highRES-model

[![Documentation Status](https://readthedocs.org/projects/highres-europe-wf/badge/?version=latest)](https://highres-europe-wf.readthedocs.io/en/latest/?badge=latest)

Welcome to the repository for the European version of the high temporal and spatial resolution electricity system model (highRES). The model is used to plan least-cost electricity systems for Europe and specifically designed to analyse the effects of high shares of variable renewables and explore integration/flexibility options. It does this by comparing and trading off potential options to integrate renewables into the system including the extension of the transmission grid, interconnection with other countries, building flexible generation (e.g. gas power stations), renewable curtailment and energy storage.

highRES is written in GAMS and its objective is to minimise power system investment and operational costs to meet hourly demand, subject to a number of system constraints. The transmission grid is represented using a linear transport model. To realistically model variable renewable supply, the model uses spatially and temporally-detailed renewable generation time series that are based on weather data.

## Getting started

To run the full workflow, three datapackages are needed:

1. Resources (3.2 MB compressed, 6.4 MB uncompressed)
2. Weatherdata (4.3 GB)
3. Geodata (260 MB compressed, 518 MB uncompressed)

The datapackages can be downloaded from [Zenodo](https://doi.org/10.5281/zenodo.14223617).

## Windows
1. Clone the repository
    - To also get the submodule, go into the cloned folder and run these two commands
        ```
        git submodule init
        git submodule update
        ```
2. Install snakemake
    - Download miniforge windows exe <https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Windows-x86_64.exe>
    - Install Miniforge
    - Open Miniforge Prompt from the start menu
    - Install the environment from the provided yaml file `mamba env create -f workflow/envs/highres_environment.yaml`
3. Activate the snakemake environment `mamba activate highres`
4. Navigate to the repository in your snakemake conda environment shell
5. Get the required input files
    ```
    zenodo_get 10.5281/zenodo.14223617  
   ```
6. Extract the required input files
    ```
    unzip resources.zip
    unzip weatherdata.zip
    unzip geodata.zip
    ```
7. Create a folder for shared input and move the geodata and weatherdata to that folder
    ```
    mkdir shared_input
    mv geodata shared_input
    mv weatherdata shared_input
    ```
8. Make sure GAMS is installed and licensed and that gamspath is set correctly in the config file
9. Run `snakemake -c all --configfile config/config_ci.yaml`. Specify your own config file by changing the file name


## Climate-robust pathways

With `robust.enabled: true` in the config, each milestone of a pathway is
solved by a loop instead of one least-cost expansion:

1. Dispatch the milestone's fleet against every climate realisation,
   minimising energy not served (ENS).
2. Expand, at least cost and with no shedding, on the realisation with the
   largest ENS share of its own demand.
3. Go back to 1, keeping what was built, until every realisation's ENS share
   is within the tolerance.

The first expansion always happens. Each value in `robust.tolerances` is a
separate pathway, in a folder `tol<value>`. With `robust.enabled: false` each
milestone is one ordinary expansion on the weather year in `parameters.years`.
The loop is in `workflow/scripts/pathway_step.py`, an example config in
`config/config_robust_fox.yaml`.

The realisations are weather years of the C2E climate data (one SSP2-4.5 run),
set in `robust.weather_years` relative to the milestone: by default the
milestone year and four years either side. A realisation is the milestone's
input set for one weather year, built by the usual rules in a folder
`<milestone>_<weather year>`. The loop needs `parameters.c2e_data: True`.

With `parameters.c2e_data: True` the solar, wind, hydro and demand inputs come
from C2E instead of ERA5: rules `build_vre_cf_inputs`, `build_hydro_capfac`
and the demand in `build_technoeconomic_inputs`. Land availability and the CF
cutoffs stay on the ERA5 weather of `base_land_year`. Each electrification
speed in `c2e_dem_elec_scenarios` is a separate pathway, in a folder `<speed>`.

### Inputs not in the data package

Put these in `resources/`:

- `gen_database.csv`, the existing plant list. Coal, biomass, gas and oil come
  from Global Energy Monitor's plant trackers, solar, wind and nuclear from a
  separate plant list
- `highres_technoeconomic_database.ods`, with the growth rows, the oil rows and
  the `sunset` column (technologies with no new build beyond plants under
  construction)
- `highres_scenarios.xls`, with `Coal`, `NaturalgasCCGTnew`, `OilCCGT` and
  `OilOCGT` in BASE
- `europe_demand_<esys>_<horizon>.csv` for each milestone, for runs without C2E

The C2E data keeps its folders as delivered: `c2e_cf_path` points at
`capacity_factor_profiles/`, `c2e_dem_path` at `demand_profiles/`.

### Running on a SLURM cluster

Start Snakemake in a `screen` session on a machine meant for longer
processes, not a shared login node (on Fox an interactive node). Snakemake
runs the small input rules itself, and each milestone is one SLURM job, sized
in the config's `robust:` block:

```bash
snakemake --configfile config/config_robust_fox.yaml --rerun-incomplete \
  --executor slurm --default-resources slurm_account=<account> runtime=12h \
  --keep-going --latency-wait 30 -j 20 -c 18 --rerun-triggers mtime
```

- Set the `paths:` block for your machine, or put it in a second config file
  given after the first (`--configfile config/config_robust_fox.yaml
  my_paths.yaml`).
- `-c` must be at least `robust.cores`, because Snakemake caps every rule's
  threads at `-c`.
- Give `runtime` a unit (`12h`). A plain number is read as seconds.
- Do not set `mem_mb_per_cpu`. It overrides each rule's own memory.
- Do not put `--job-name` in `slurm_extra`. The executor sets it itself, and
  with a second one Snakemake hangs after "Execute N jobs".
- `--rerun-triggers mtime` keeps code changes from rebuilding the capacity
  factors.
- To run one milestone only, give its `capacity_ledger.csv` as an absolute
  path right after `snakemake`.

Follow a milestone in `<milestone>/robust.log`. If a job or Snakemake dies, run
the same command again: finished milestones are kept, and an unfinished one
starts over. The default target is each milestone's capacity ledger. The
analysis files (`results.db`, parquet) are not built, because their rule runs
where Snakemake runs and needs about 50 GB.

### Time and disk

At full year with 28 zones and the CPLEX settings in the example config, a
dispatch takes about 7 min and 18 GB, an expansion about 1 h and 21 GB.
`predual -1` is what makes it fast (dispatch 2.5 h to 7 min, expansion 4 h to
1 h). More threads were slower, and crossover (`solutiontype 1`) takes hours.
A robust milestone takes about 2 GB of disk, most of it in the solve folders
under `robust/`.

## Documentation 
[Documentation](https://highres-europe-wf.readthedocs.io/en/latest/)
