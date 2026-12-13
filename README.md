# CAMBER
### Three Missions. One Budget. Hundreds of Decisions.

**CAMBER** is an AI-assisted marketing budget allocation and decision-support system designed to help marketing agencies make evidence-based campaign spending decisions.

When an agency manages hundreds of marketing requests across multiple client campaigns, deciding where every dollar should go becomes a complex optimization problem. Different campaigns have different goals, performance metrics, constraints, and available evidence.

CAMBER brings these competing priorities into one decision-making system.

## The Problem

Marketing teams must balance multiple objectives while working with limited budgets and incomplete performance evidence.

A campaign decision cannot rely on cost alone. It must consider the client's goals, historical performance, delivery constraints, qualifying outcomes, and the reliability of available evidence.

CAMBER addresses this challenge by evaluating campaign requests systematically and producing budget allocation recommendations supported by evidence.

## Three Decision Objectives

CAMBER evaluates marketing allocation through three distinct objectives:

| Objective | Purpose |
|---|---|
| **Lowest Cost per Outcome** | Prioritize eligible opportunities that achieve outcomes efficiently. |
| **Highest Net Value** | Prioritize opportunities based on their expected net contribution. |
| **Maximum Confirmed Outcomes** | Maximize the number of outcomes supported by available evidence and delivery capacity. |

Each objective represents a different business priority. CAMBER evaluates decisions according to the selected objective rather than applying one allocation strategy to every situation.

## How CAMBER Works

1. **Data Analysis** — Examines historical campaign performance, client goals, budgets, and available evidence.
2. **Evidence Evaluation** — Reviews relevant delivery and outcome data, completed A/B comparisons, and campaign constraints.
3. **Decision Processing** — Evaluates eligible opportunities against the selected objective and applicable limits.
4. **Budget Allocation** — Recommends where funds should be allocated and calculates any remaining unallocated budget.
5. **Decision Explanation** — Produces supporting metrics, evidence references, and a rationale for each recommendation.

When the available evidence is insufficient, CAMBER can leave a decision unresolved rather than inventing a result or making an unsupported recommendation.

## Key Principles

- **Evidence-based decisions:** Recommendations are grounded in available campaign data.
- **Budget accountability:** Every allocation is reconciled against the original budget.
- **Constraint awareness:** Eligibility, spending limits, and delivery capacity are considered.
- **Transparency:** Decisions include supporting metrics and evidence references.
- **Deterministic behaviour:** Identical inputs and conditions should produce consistent results.
- **Responsible allocation:** Remaining funds can stay unallocated when supported opportunities are insufficient.

## Technical Architecture

CAMBER is organized into modular components:

| Component | Responsibility |
|---|---|
| `main.py` | Main execution and output generation |
| `config.py` | Project configuration and data paths |
| `data/` | Data access, evidence retrieval, and repository operations |
| `engine/` | Allocation logic, objective evaluation, evidence rules, and delivery resolution |
| `utils/` | Shared utilities and import support |
| `evaluation/` | Evaluation and performance analysis |

**Technology:** Python, SQLite, CSV-based data processing, and modular decision-engine components.

## Evaluation Results

CAMBER was evaluated against 500 campaign requests.

| Evaluation outcome | Result |
|---|---:|
| Passed | 489 |
| Unresolved | 11 |
| Failed | 0 |
| Total requests | 500 |

**Budget reconciliation:**

| Metric | Amount |
|---|---:|
| Original budget | $70,136 |
| Allocated budget | $63,561 |
| Unallocated budget | $6,575 |

The unallocated amount represents budget that was not forced into unsupported or unavailable opportunities.

## Repository Structure

```text
CAMBER/
├── README.md
├── .gitignore
└── code/
    ├── main.py
    ├── config.py
    ├── data/
    ├── engine/
    ├── evaluation/
    └── utils/
```

## Getting Started

Clone the repository:

```bash
git clone https://github.com/daksaanand2505/Camber-HackerRank-Dec26.git
cd Camber-HackerRank-Dec26
```

Install the required Python dependencies according to the project environment, then configure the dataset paths in `code/config.py` as needed.

**Note:** The original challenge dataset and submission artifacts are not included in this public repository. The application requires the expected input data files to be available locally.

## Project Background

CAMBER was developed for the **HackerRank Orchestrate – December 2026** challenge.

This project explores how structured evidence evaluation, optimization logic, and transparent decision-making can improve real-world marketing budget allocation.

---

**CAMBER — Making every marketing decision count.**