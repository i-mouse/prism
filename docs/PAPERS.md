# Research papers

The 15 PDFs used by the eval harness (12 dev papers + 3 golden papers: CoT, ReAct, Reflexion)
are not committed to this repository. They are third-party arXiv papers. 9 are CC BY 4.0
(sharing allowed with credit); 4 are under arXiv's non-exclusive licence, which gives no right
to redistribute; 2 are non-commercial (CC BY-NC-SA, CC BY-NC-ND). One rule for all: none are
committed. Copyright in every paper below stays with its authors.

## Fetching them

```
uv run python scripts/fetch_papers.py
```

Run from `Prism.PythonService/`. The script reads `scripts/papers_manifest.json`, skips any
paper already present with the correct sha256, and downloads anything missing straight from
arXiv, verifying the hash before it's kept. CI runs the same script, caching the result on
the manifest's hash (`.github/workflows/eval.yml`).

## Papers

| filename | arXiv | licence |
|---|---|---|
| 2610.10590v1.pdf | [arxiv.org/abs/2610.10590](https://arxiv.org/abs/2610.10590) | CC-BY-4.0 |
| 2610.10871v1.pdf | [arxiv.org/abs/2610.10871](https://arxiv.org/abs/2610.10871) | CC-BY-4.0 |
| 2610.11132v1.pdf | [arxiv.org/abs/2610.11132](https://arxiv.org/abs/2610.11132) | CC-BY-4.0 |
| 2610.11135v1.pdf | [arxiv.org/abs/2610.11135](https://arxiv.org/abs/2610.11135) | CC-BY-NC-SA-4.0 |
| 2610.11291v1.pdf | [arxiv.org/abs/2610.11291](https://arxiv.org/abs/2610.11291) | CC-BY-4.0 |
| 2610.11312v1.pdf | [arxiv.org/abs/2610.11312](https://arxiv.org/abs/2610.11312) | arXiv non-exclusive licence 1.0 |
| 2610.11519v1.pdf | [arxiv.org/abs/2610.11519](https://arxiv.org/abs/2610.11519) | CC-BY-4.0 |
| 2610.12114v1.pdf | [arxiv.org/abs/2610.12114](https://arxiv.org/abs/2610.12114) | arXiv non-exclusive licence 1.0 |
| 2610.12124v1.pdf | [arxiv.org/abs/2610.12124](https://arxiv.org/abs/2610.12124) | arXiv non-exclusive licence 1.0 |
| 2610.12168v1.pdf | [arxiv.org/abs/2610.12168](https://arxiv.org/abs/2610.12168) | arXiv non-exclusive licence 1.0 |
| 2610.12176v1.pdf | [arxiv.org/abs/2610.12176](https://arxiv.org/abs/2610.12176) | CC-BY-4.0 |
| 2610.12375v1.pdf | [arxiv.org/abs/2610.12375](https://arxiv.org/abs/2610.12375) | CC-BY-NC-ND-4.0 |
| cot.pdf | [arxiv.org/abs/2201.11903](https://arxiv.org/abs/2201.11903) (v6) | CC-BY-4.0 |
| react.pdf | [arxiv.org/abs/2210.03629](https://arxiv.org/abs/2210.03629) (v3) | CC-BY-4.0 |
| reflexion.pdf | [arxiv.org/abs/2303.11366](https://arxiv.org/abs/2303.11366) (v4) | CC-BY-4.0 |

Licences checked on each paper's arXiv abs page on 2026-11-29. Copyright in each paper stays
with its authors; nothing above grants any right beyond what that licence itself grants.
