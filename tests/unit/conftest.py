"""Recreate the catalog manifest that the catalog tests read.

`artifacts/` is not in git, but the manifest depends only on the approved CSV files,
which are. Without this step the catalog tests fail or skip on a clean clone.
"""
from module1_intake.nlp.qa_pipeline.catalog import DATASETS, DEFAULT_BUILD, MANIFESTS
from shared.db.importer import build_manifest, write_manifest


def pytest_configure(config):
    if (MANIFESTS / f'{DEFAULT_BUILD}.json').is_file():
        return
    build, raw, _ = build_manifest(DATASETS)
    write_manifest(build, raw, MANIFESTS)
    if build != DEFAULT_BUILD:
        raise RuntimeError(f'data/datasets does not match the catalog build {DEFAULT_BUILD}: got {build}')
