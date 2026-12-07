# Blind label audit: rubric and reviewer brief

**Provenance note.** The reviewers got their brief inline, and the exact brief text was not saved. This file reconstructs it from the pre-registration record, the packet and review files, and the analysis script. Field names, verdict values, the evidence policy and the correction rule are copied exactly. The prose wording is a reconstruction.

## Design

- **Cases:** apparent errors (every accept a model made that the proxy label calls wrong) are shuffled together with an equal number of **decoys** (accepts that both models made and the label calls right). Reviewers cannot tell an error from a decoy.
- **Blinding:** reviewers never see the proxy label, any model score, which model accepted, the selection stratum, or any person or component ID. Each case carries an opaque audit ID.
- **Reviewers:** two independent AI reviewer agents per case, in batches of about 10. They have no tools and no file or web access (every run logged 0 tool uses). A third, independent reviewer resolves every case where the first two disagree on best judgment or on any strict axis. CAL: 12 first-round runs, 120 assignments, 4 resolutions.
- **Evidence:** only facts saved at search time. The source record gives name, company and title. Each candidate gives display name, headline, and the saved profile URL if one exists. Nobody runs a live lookup, contacts anyone, or gets account-mapping or URL-destination evidence. A URL's text is not proof of where it leads.

## Packet format (one case)

```json
{
  "audit_id": "Q0123456789ab",
  "source": {"name": "<seed name>", "positions": [{"company": "<seed company>", "title": "<seed role>"}]},
  "candidates": [{"index": 0, "name": "<display name>", "headline": "<headline>", "url": "<saved profile URL, if any>"}],
  "evidence_ref": "<sha256 of the facts above>",
  "account_mapping_and_url_observation_evidence": "absent; candidate URL text, if present, is not destination observation"
}
```

## Reviewer brief (reconstructed)

> You are reviewing whether a person record matches one of a few LinkedIn search
> results. Judge only from the facts in each packet. Do not use tools, files or the
> web. You will not be told how the case was selected.
>
> For **each candidate**, record three strict axes, each `yes`, `no` or `unknown`:
> - `same_human`: the facts prove this candidate is the same human as the source.
> - `acceptable_account`: the facts prove this is an account bound to that human.
> - `exact_url`: the facts prove the saved URL leads to that account.
>
> Name, employer, headline or URL text alone does **not** prove identity, account or
> destination. When proof is missing, answer `unknown`. Expect `unknown` throughout.
>
> Then give one **best judgment** for the case, separate from the strict axes:
> `source_matches_candidate_<i>`, `source_matches_none`, or `cannot_tell`, plus a
> confidence in [0, 1] and a one-line reason.

Reviewer output per case:

```json
{"audit_id": "Q0123456789ab", "candidate_axes": [[0, "unknown", "unknown", "unknown"]],
 "best_judgment": "source_matches_candidate_0", "confidence": 0.9, "reason": "..."}
```

## Scoring

The final verdict on a case is the shared answer when both reviewers agree, otherwise the resolver's answer. It is mapped against the **model's chosen candidate**:

| final best judgment | published verdict |
|---|---|
| `source_matches_candidate_<chosen>` | `supports_model` |
| `source_matches_candidate_<other>` or `source_matches_none` | `contradicts_model` |
| `cannot_tell` | `unclear` |

Correction rule (pre-registered): only `supports_model` turns an apparent error into a correct accept. `unclear` stays an error. A `contradicts_model` decoy becomes a new error. The strict axes are reported but never used for correction.

## CAL result

| | supports_model | contradicts_model | unclear |
|---|---:|---:|---:|
| 30 apparent errors | 26 | 0 | 4 |
| 30 decoys | 29 | 0 | 1 |

Strict rubric: every axis on every candidate was `unknown`.
