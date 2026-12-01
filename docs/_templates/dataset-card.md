---
doc_id: dataset-template
title: <Dataset name>
status: active
license: <SPDX id, e.g. cc-by-4.0, mit, apache-2.0, custom>
license_url: <link>
attribution: |
  <required attribution string, verbatim, used in downstream LICENSE blocks>
upstream_url: <source>
upstream_revision: <commit SHA or HF revision id, or 'TODO-backfill' if unknown>
collected_year: <YYYY>
size_records: <N>
size_bytes: <N>
modality: text
contains_pii: unknown
contamination_with: []
used_by:
  exp: []
  findings: []
  models: []
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
kind: dataset-card
---

# <Dataset name>

Gebru/datasheets-for-datasets formatted card. Each section corresponds
to one of the seven question-categories of the Gebru et al. 2018
template (https://arxiv.org/abs/1803.09010), adapted for lab use with
an additional "Contamination & PII notes" section to surface lab-specific
risks.

## Motivation
Why was the dataset built; who funded; who is responsible.

## Composition
What's a record; how many; what categories; what's missing; raw vs labelled;
relationships between instances; recommended splits.

## Collection
How was data acquired; who participated; consent; ethical review;
preprocessing/cleaning/labelling pipeline; relation to raw source.

## Uses
Intended uses; tasks the dataset has been used for; tasks for which the
dataset should NOT be used.

## Distribution
How is it distributed; license; restrictions; trademark/patent encumbrances.

## Maintenance
Who maintains; how to contact; update cadence; versioning policy;
deprecation policy.

## Contamination & PII notes (lab-specific)
Known overlap with eval suites; PII status; lab-applied scrubs; attribution
to known upstream issues.
