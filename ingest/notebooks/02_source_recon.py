# %% [markdown]
# # Chapter 2 - Source reconnaissance (guided notebook)
# Run top to bottom after `prometheus fixture --source all`. Each source has one cell that prints
# the measured facts and shows its plot. Your job is the judgement: read the output, then write
# your conclusions into the **Your findings** line of that source in `docs/sources.md`.
# (Open as a notebook with VS Code, or `jupytext --to ipynb 02_source_recon.py`.)

# %%
import json, pathlib, sys
sys.path.insert(0, "ingest/src")                      # run from the repo root
from prometheus import recon

FIXTURES, DOCS = "ingest/tests/fixtures", pathlib.Path("docs")
print("fixtures found for:", recon._sources_with_fixtures(FIXTURES))


def show(source: str, n_rows: int = 3):
    """Profile one source from its fixtures, print the facts, save and display the plot."""
    batches = recon.fixture_batches(source, FIXTURES)
    if not batches:
        return print(f"no fixture for {source}: run `prometheus fixture --source {source}`")
    rows = recon.rows_from(source, batches)
    prof = recon.profile(source, rows)
    print(recon.render_markdown(source, prof, [b.meta["fixture"] for b in batches]))
    print("\n-- first rows --")
    for r in rows[:n_rows]:
        print({k: v for k, v in r.items() if v not in (None, "")})
    print("\n-- raw head of first fixture --")
    print(batches[0].content[:300])
    png = recon.plot_source(source, rows, str(DOCS / "figures" / f"{source}.png"))
    try:
        from IPython.display import Image, display
        display(Image(png))
    except ImportError:
        print("plot saved:", png)

# %% [markdown]
# ## usgs
# For `usgs` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Measure how many hours pass between `ts_event` and `ts_updated`, what share is `reviewed`, and how many rows are not `earthquake`. Confirm longitude comes first.

# %%
show("usgs")

# %% [markdown]
# ## gdacs
# For `gdacs` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Confirm the timestamps match a known quake's UTC time (GDACS has no zone). Check whether each alert level really returned its own rows, and which severity units appear for FL, VO and WF.

# %%
show("gdacs")

# %% [markdown]
# ## eonet
# For `eonet` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Count events per category, how many have more than one geometry point, and whether any week hits an apparent truncation.

# %%
show("eonet")

# %% [markdown]
# ## firms
# For `firms` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Check `acq_time` padding, the day/night split, and repeated pixels across days that look like industrial heat sources.

# %%
show("firms")

# %% [markdown]
# ## ngdc
# For `ngdc` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Open the raw JSON. Write down the TRUE item field names, then fix `ngdc.py` if they differ from the ones assumed. Count events with partial dates.

# %%
show("ngdc")

# %% [markdown]
# ## nws_alerts
# For `nws_alerts` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Count alerts with null geometry, list the UTC offsets seen, and note how long alerts typically last (`ts_end - ts_event`).

# %%
show("nws_alerts")

# %% [markdown]
# ## openfema
# For `openfema` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Count distinct `disasterNumber` versus rows, and measure days from incident begin to declaration.

# %%
show("openfema")

# %% [markdown]
# ## reliefweb
# For `reliefweb` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Confirm the nested field shapes the parser expects (`date`, `primary_country`, `type`) against the raw JSON.

# %%
show("reliefweb")

# %% [markdown]
# ## open_meteo
# For `open_meteo` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Compare requested and grid coordinates, count nulls, and find the most recent date the archive actually serves.

# %%
show("open_meteo")

# %% [markdown]
# ## gdelt
# For `gdelt` answer the seven points in docs/sources.md:
# 1 fixture saved   2 schema/units/nullability   3 time semantics   4 geographic semantics
# 5 update semantics   6 limits and licence   7 one plot you can explain
# **Verify first:** Measure MB per file (for the download estimate), the share with missing coordinates, and the gap between `SQLDATE` and `DATEADDED`.

# %%
show("gdelt")

# %% [markdown]
# ## Case-study candidates (Chapter 2.6)
# After ingesting USGS for the study window: list M7+ events, then verify each on the USGS event page.
# Verified so far: Myanmar 2025-03-28 M7.7 and Kamchatka 2025-07-29 M8.8.

# %%
recon.main(["candidates", "--min-mag", "7", "--data-dir", "data"])

# %% [markdown]
# ## Checkpoint 2 self-test
# Answer from memory, then compare with section 13 of docs/sources.md:
# 1. Time zone and unit of every source?  2. How do you detect a revised record?  3. Which clock for GDELT, and why?
