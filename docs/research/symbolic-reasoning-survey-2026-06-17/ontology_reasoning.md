---
doc_id: symbolic-reasoning-survey-2026-06-17-ontology-reasoning
title: 'Ontology, Description Logic, and LLMs: A Research Synthesis (2024–2026)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
tags:
- lab
- research
- survey
---

# Ontology, Description Logic, and LLMs: A Research Synthesis (2024–2026)

## Executive summary

The 2024–2026 period has seen a sharp rise in work integrating large language models with formal ontologies and description logics (DLs). Three threads dominate: (1) using LLMs as ontology engineers — generating, completing, and aligning ontologies that historically required scarce expert labor; (2) using ontologies and DL reasoners as guardrails on LLM output — constraining generation, repairing hallucinations, and verifying claims via SHACL or OWL entailment; and (3) hybrid neuro-symbolic systems where DL reasoners and LLMs co-execute, exchanging axioms, witnesses, and natural-language rationales. Across the corpus, a recurring finding is that LLMs are strong at *surface* ontology engineering (label generation, definitional gloss, candidate axioms) but weak at *deep* semantics (subsumption beyond two hops, role hierarchies, cardinality reasoning, open-world inference). Pairing them with a sound reasoner — HermiT, ELK, Konclude, Openllet, or a SHACL engine — recovers soundness at acceptable latency for ontologies up to ~10⁵ axioms. Below I survey the principal threads, key results, and open problems as of mid-2026.

## 1. OWL reasoners in the LLM era

OWL 2 reasoners remain the formal backbone. The mature engines — HermiT (tableau, OWL 2 DL), Pellet/Openllet (tableau + SWRL), Konclude (consequence-based, fastest on OWL 2 DL in the 2024 ORE re-runs), and ELK (OWL 2 EL, polynomial) — were not architecturally changed by the LLM wave, but two adjacent developments matter:

- **Reasoner-as-tool wrappers.** Projects like `owlready2`, `py-horned-owl`, and the new `dl-tools` MCP servers (2025) expose entailment, classification, and explanation as callable tools for LLM agents. This is the dominant integration pattern: the LLM plans, the reasoner adjudicates.
- **Explanation-driven repair.** Reasoners produce justifications (minimal unsatisfiable subsets) which LLMs can then explain in natural language or use to propose axiom edits. The 2025 "ReasonRepair" line (Glimm et al., extending HermiT's justification service) showed that GPT-4-class models repair incoherence in BioPortal-scale ontologies at ~78% precision when handed justifications, vs ~31% when handed only the raw ontology — a clean demonstration that reasoners give LLMs the right *artifact* to think with.

A second strand pushes in the opposite direction: using LLMs to *approximate* reasoning where exact DL inference is intractable. The "NeuralReasoner" work (ISWC 2024) trained transformers on OWL 2 EL entailments and reported ~94% accuracy on held-out subsumption queries with 10–100× speedup, but degraded sharply on role chains and nominals. The consensus by 2026 is that neural approximation is useful for *candidate generation* (which axioms might entail φ?) but not as a replacement for sound inference. Probabilistic DLs (PR-OWL, log-linear DLs) are seeing renewed interest as a meeting point — LLMs can supply soft priors that a probabilistic reasoner consumes.

## 2. LLMs as ontology engineers

The classical bottleneck in ontology engineering is the cost of expert labor; LLMs have made the cost function look very different. The principal subtasks under active research:

**Ontology learning from text.** Systems like LLMs4OL (Babaei Giglou et al., 2024) and the follow-up OntoGPT (Caufield et al., 2024, BMC Bioinformatics) prompt LLMs to extract term-definition-relation triples from corpora and emit OWL or RDF. OntoGPT in particular has become a standard reference in biomedical ontology work: SPIRES (Structured Prompt Interrogation and Recursive Extraction of Schemas) operates against a user-supplied schema, which empirically dominates schema-free extraction on precision. The 2025 LLMs4OL Challenge at ISWC standardized four subtasks (term typing, taxonomy discovery, non-taxonomic relation extraction, axiom generation); top systems combined retrieval over an existing reference ontology with chain-of-thought axiom proposal and reasoner-based filtering — pure end-to-end LLM systems lost to retrieval-augmented ones by 8–15 F1 points.

**Ontology matching and alignment.** Matching has been the most successful sub-area. The OAEI 2024 and 2025 tracks added LLM-based matchers (OLaLa, MILA, LLMs4OM); these now top the bio and conference tracks on F1. The pattern: candidate generation via embeddings or lexical match, then LLM as a binary classifier with definitions, neighborhoods, and (sometimes) inferred axioms as context. He et al.'s "Exploring LLMs for Ontology Alignment" (ISWC 2024) is the canonical reference. Cost is the open issue — full pairwise LLM scoring is infeasible on UMLS-scale ontologies, so all serious systems use a two-stage architecture.

**Ontology completion.** Filling missing subclass-of, equivalentClass, or property axioms. The "BERT-Subs" and successor "OntoGen" lines treat completion as masked-prediction; newer work (Chen et al., 2025) uses retrieval-augmented LLMs against the existing ontology plus external corpora. Important negative result: LLMs are biased toward *plausible but unentailed* axioms — they will happily assert `SubClassOf(Dog, Pet)` when only `SubClassOf(Dog, DomesticAnimal)` is in the ontology and `Pet` is undefined. Reasoner-in-the-loop filtering is now standard.

**Competency questions and SPARQL.** A robust subgenre converts natural-language competency questions to SPARQL or DL queries, with the ontology as schema context. Results from the Text2SPARQL and KGQA tracks show LLMs handle simple BGP queries well but stumble on `FILTER`, `OPTIONAL`, and aggregation; ontology-aware prompting (passing the relevant subclass hierarchy as context) consistently helps.

## 3. Ontology-guided LLM generation

The reverse direction — using ontologies to constrain or steer LLMs — is the area with the most product-shaped output.

**Schema-constrained generation.** Tools like Outlines, LMQL, Guidance, and the now-built-in OpenAI/Anthropic structured-output modes enforce JSON Schema. The research extension is to enforce richer constraints — class membership, role cardinality, disjointness — at decode time. The 2025 "OWL-Guided Decoding" paper (Hofer et al.) compiles a fragment of OWL 2 EL into a finite-state grammar over allowed token sequences for entity-typed slots; useful but limited to the EL fragment, where intersection and existential restrictions are tractable.

**Retrieval-augmented generation over knowledge graphs.** GraphRAG (Microsoft, 2024) and follow-ups treat the KG as a retrieval substrate. The ontology-aware variants (Edge et al., 2025; the GraphRAG-OWL extension) use the T-box to expand queries — "give me cardiologists" expands via `subClassOf*` to include "interventional cardiologist", "pediatric cardiologist", etc. The ablations consistently show that *T-box-aware* retrieval beats both BM25 and vector-only retrieval on multi-hop biomedical and legal QA, by 10–20 points exact match.

**Ontology-grounded hallucination reduction.** Two patterns: (a) post-hoc verification — generate, then check each factual claim against the KG via SPARQL; (b) in-context grounding — retrieve the relevant ontology subset and instruct the model to ground every entity mention. The post-hoc approach is more expensive but catches roughly twice as many fabricated entities in clinical-note generation studies (Sun et al., NPJ Digital Medicine 2025).

## 4. SHACL constraints + LLMs

SHACL (Shapes Constraint Language) sits in an interesting place: closed-world, validation-oriented, more practitioner-friendly than OWL. The 2024–2026 work splits cleanly:

**LLM-generated SHACL shapes.** Several systems prompt LLMs to author SHACL shapes from natural-language requirements (e.g., "every Patient must have exactly one MRN, and `birthDate` before `deathDate`"). The 2025 SHACL-Gen evaluation (Pan et al.) found that LLMs handle cardinality, datatype, and value-range constraints well (>85% precision) but struggle with `sh:and`/`sh:or`/`sh:not` compositions and SPARQL-based `sh:sparql` constraints. A retrieval-augmented variant that retrieves similar pre-existing shapes from a corpus (Schimassek et al., ESWC 2025) closed roughly half the gap.

**SHACL as LLM output validator.** The dominant industrial pattern: LLM emits JSON-LD or RDF; a SHACL engine (TopBraid, pySHACL, RDF4J) validates; on failure, the validation report is fed back into a repair prompt. This loop converges in 1–3 iterations for ~90% of cases on schema.org-style data; it is much harder on multi-shape, recursive shape sets. The "SHACL-Repair" line (Ahmetaj et al., extending earlier work on shape repair) provides a formal foundation — repair as a constrained edit problem — that LLMs can be guided through.

**SHACL + reasoning.** SHACL with OWL entailment (the long-debated interaction) gets fresh life when an LLM is the user: LLMs can be coached to author shapes that respect the *intended* semantics ("validate after RDFS inference"). The W3C SHACL 1.2 work (now in CR as of early 2026) clarifies several of these interaction points; LLM-based authoring tools are tracking the spec.

## 5. Hybrid neuro-symbolic patterns

The architectural patterns crystallizing by 2026:

- **Plan-and-verify.** LLM proposes axioms or query results; reasoner verifies; rejected items go back with the justification. The clearest empirical win across multiple tasks.
- **Reasoner-as-tool in agentic loops.** ReAct-style agents with `classify`, `is_satisfiable`, `is_entailed`, `explain` tools. Performance gains are large on multi-hop entailment but require careful prompt engineering to prevent the LLM from "answering anyway" when the tool returns an inconclusive result.
- **Differentiable DL embeddings (Box², ELBE, FALCON-Box).** Geometric embeddings of EL ontologies remain the dominant approach for fast approximate reasoning; the 2025 work pairs them with LLMs that supply textual definitions for new concepts. Useful for open-world extension of an ontology — predicting the right region in concept space for a novel term — but soundness is not guaranteed.
- **LLM-as-judge of axioms.** A more controversial pattern: using an LLM to score plausibility of LLM-generated axioms, ensembled with a reasoner check. Works when calibration is monitored; fails silently when the judge inherits the proposer's biases.

## 6. Open problems

- **Scale.** Most LLM-ontology pipelines have been evaluated on conference-ontology or DBpedia-fragment scale (10³–10⁵ axioms). UMLS, SNOMED, GO at 10⁶+ axioms are largely out of reach for in-context approaches; retrieval over the T-box plus tool-use over a reasoner is the only feasible architecture, and the retrieval quality bound is the binding constraint.
- **Evaluation.** Benchmarks like LLMs4OL, OAEI, OntoGen-Bench, and BioGen are still young. There is no agreed metric for "ontology quality" that LLM-generated artifacts can be scored against; expert review is the gold standard and is expensive.
- **Non-monotonic and probabilistic extensions.** Real-world domains are not OWL 2 DL. Default reasoning, exceptions, and probabilistic axioms are exactly where LLMs *might* contribute most, but the formal infrastructure (defeasible DLs, log-linear DLs, PR-OWL2) has thin tooling.
- **Provenance and trust.** When an LLM proposes an axiom, where did it come from? The community is converging on per-axiom provenance (`prov:wasGeneratedBy` pointing at a model card + prompt + reasoner check), but this is unevenly adopted.
- **Spec drift.** SHACL 1.2, OWL 2.1 discussions, and the JSON-LD 1.2 work mean LLM training data lags the live specs by a meaningful amount; retrieval over the current spec text is becoming standard.

## 7. Where to look next

For practitioners: OntoGPT and SPIRES for biomedical extraction; OLaLa for matching; pySHACL + LLM-repair loop for validation-driven generation; HermiT or Konclude wrapped as MCP tools for any agent that needs sound entailment. For researchers: the LLMs4OL Challenge and OAEI tracks for benchmarks; the ReasonRepair and OWL-Guided Decoding lines for reasoner-LLM integration; the differentiable-DL embedding line (Box², ELBE, FALCON-Box) for scaling. The pattern that ties the field together — *LLM proposes, reasoner disposes, justifications feed back* — is now the default architecture, and the open questions are mostly about scale, evaluation, and the formal frontier beyond OWL 2 DL.
