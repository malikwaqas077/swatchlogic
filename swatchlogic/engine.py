"""Wires the pieces together for the dashboard and the API."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import yaml

from .data import DB_PATH, connect
from .learn import train
from .mine import recommend
from .quote import Brief, make_quote
from .rules import RULES_FILE, load_rules, rule_to_yaml


class Engine:
    def __init__(self, db_path: Path = DB_PATH, rules_file: Path = RULES_FILE):
        self.con = connect(db_path)
        self.rules_file = rules_file
        self.models = train(self.con)
        self.tiers = dict(self.con.execute("SELECT customer_id, tier FROM customers").fetchall())
        self.reload_rules()

    # ------------------------------------------------------------------ rules
    def approved_rules(self) -> list[dict]:
        rows = self.con.execute("""SELECT rule_yaml FROM rule_decisions d WHERE decision = 'approved'
                                   AND id = (SELECT MAX(id) FROM rule_decisions WHERE rule_id = d.rule_id)""").fetchall()
        return [yaml.safe_load(r[0])[0] for r in rows]

    def reload_rules(self):
        self.rules = load_rules(self.rules_file, extra=self.approved_rules())

    def suggestions(self) -> list[dict]:
        decided = {r[0]: r[1] for r in self.con.execute(
            "SELECT rule_id, decision FROM rule_decisions ORDER BY id").fetchall()}
        out = recommend(self.models.history, load_rules(self.rules_file))
        for s in out:
            s["decision"] = decided.get(s["id"])
        return out

    def decide(self, suggestion: dict, decision: str, by_role: str, reason: str):
        rule = dict(suggestion["rule"])
        rule["added"] = datetime.now().date().isoformat()
        rule["source"] = f"{rule['source']}; {decision} by {by_role}: {reason}"
        self.con.execute("INSERT INTO rule_decisions (decided_on, rule_id, decision, by_role, reason, rule_yaml) "
                         "VALUES (?,?,?,?,?,?)", (datetime.now().isoformat(timespec="seconds"), suggestion["id"],
                                                  decision, by_role, reason, rule_to_yaml(rule)))
        self.con.commit()
        self.reload_rules()

    def reset_decisions(self):
        self.con.execute("DELETE FROM rule_decisions")
        self.con.commit()
        self.reload_rules()

    # ------------------------------------------------------------------ quotes
    def quote(self, brief: Brief, log: bool = True):
        q = make_quote(brief, self.rules, self.models, self.tiers)
        if log:
            self.con.execute("INSERT INTO quote_log (created_on, brief_json, result_json) VALUES (?,?,?)",
                             (datetime.now().isoformat(timespec="seconds"), json.dumps(asdict(brief)),
                              json.dumps(q.summary(), default=str)))
            self.con.commit()
        return q
