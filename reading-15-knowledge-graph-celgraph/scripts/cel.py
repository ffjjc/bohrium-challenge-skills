#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module: one pass that turns paragraphs into frames, alignments and answers.

Kept as a single stage on purpose: frames, the lattice and the answers are three
views of the same clause set, so rebuilding them together avoids the classic bug
where the graph and the query results drift apart after an edit.

Outputs (in --work):
  frames.json      sentence frames with measure / conditions / polarity / strength
  alignments.json  hierarchy-aware decisions (merged / distinct / undecided + part_of)
  lattice.json     claim lattice nodes with consistency status
  queries.json     the question set this material can actually support
  answers.json     one answer per question, each with evidence or an explicit why
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import answer as answer_mod  # noqa: E402
import common  # noqa: E402
import frame as frame_mod  # noqa: E402
import lattice as lattice_mod  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    work = Path(args.work)

    paragraphs = common.read_json(work / "paragraphs.json").get("paragraphs", [])
    entities = common.read_json(work / "entities.json").get("entities", [])

    frames = frame_mod.build_frames(paragraphs, entities) if paragraphs and entities else []
    common.write_json({"frames": frames}, work / "frames.json")

    alignments = lattice_mod.align(entities) if entities else []
    common.write_json({"alignments": alignments}, work / "alignments.json")

    lat = lattice_mod.build_lattice(frames, entities) if frames else []
    common.write_json({"lattice": lat}, work / "lattice.json")

    qs = answer_mod.propose(frames, entities, paragraphs) if frames else []
    common.write_json({"queries": qs}, work / "queries.json")

    answers = answer_mod.answer(qs, frames, entities, lat) if qs else []
    common.write_json({"queries": answers}, work / "answers.json")

    answered = sum(1 for a in answers if a.get("found"))
    hier = sum(1 for a in alignments if a.get("hierarchy") == "part_of")
    print(f"frames={len(frames)}, alignments={len(alignments)} (part_of={hier}), "
          f"lattice={len(lat)}, answered={answered}/{len(answers)}")
    if not frames:
        print("warning: no frame found; the material may contain no two-entity clause",
              file=sys.stderr)


if __name__ == "__main__":
    main()
