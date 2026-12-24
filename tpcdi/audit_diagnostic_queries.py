"""Targeted Appendix A comparisons and privacy-preserving diagnostic probes."""
from dataclasses import dataclass, field
from decimal import Decimal
from functools import partial

from scripts.diagnostics.check_source_consistency import check_dob


@dataclass(frozen=True)
class Query:
    label: str
    columns: tuple
    sql: str
    automatic: bool = True

    def execute(self, query):
        raw, _, error = query(self.sql)
        if error:
            return {"unavailable": error}
        try:
            row, = raw.decode().splitlines()
            values = row.split("\t")
            if len(values) != len(self.columns):
                raise ValueError
            return dict(zip(self.columns, (scalar(v) for v in values)))
        except (UnicodeError, ValueError):
            return {"unavailable": "Unexpected query output"}


def scalar(value):
    if value == "NULL":
        return None
    if value.lstrip("-").isdigit():
        return int(value)
    return value


@dataclass
class Plan:
    clause: str | None = None
    transformation: str | None = None
    queries: tuple = ()
    explain: object = None
    source_probe: object = None

    def collect(self, query, source):
        data = {probe.label: probe.execute(query) for probe in self.queries
                if query is not None and probe.automatic}
        if source is not None and self.source_probe:
            try:
                data["local_source"] = self.source_probe(source)
            except (OSError, ValueError, KeyError) as exc:
                data["local_source"] = {"unavailable": type(exc).__name__}
        result = self.explain(data) if self.explain else {}
        result.setdefault("status", "OBSERVED" if any("unavailable" not in v for v in data.values())
                          else "INSUFFICIENT_EVIDENCE")
        result.setdefault("finding", "Run the suggested SELECT queries against the matching warehouse."
                          if self.queries else "No targeted probe is registered; inspect the Appendix A predicate.")
        result["observations"] = data
        return result, {probe.label + " — " + (self.transformation or "warehouse"): probe.sql
                        for probe in self.queries}


TRANSFORMS = {
    "DimCustomer": "09_dimcustomer.sql / phase11_customer.sql",
    "DimAccount": "10_dimaccount.sql / phase11_account.sql",
    "DimBroker": "03_dimbroker.sql",
    "DimSecurity": "05_finwire_transform.sql",
    "DimCompany": "05_finwire_transform.sql",
    "Financial": "05_finwire_transform.sql",
    "Prospect": "08_prospect.sql / phase11_prospect.sql",
    "FactWatches": "15_factwatches.sql / phase11_watches.sql",
    "FactHoldings": "14_factholdings.sql / phase11_cash_holdings.sql",
    "FactCashBalances": "13_factcashbalances.sql / phase11_cash_holdings.sql",
    "FactMarketHistory": "phase09_market_transform.sql / phase11_market.sql",
    "DimTrade": "12_dimtrade.sql / phase11_trade.sql",
    "DImessages": "adapted/tpcdi_validation.sql",
}
CLAUSES = {
    "DimCustomer": "4.5.4 / 4.6.4", "DimAccount": "4.5.1 / 4.6.1", "DimBroker": "4.5.2",
    "DimCompany": "4.5.3", "DimSecurity": "4.5.6", "Financial": "4.5.14",
    "Prospect": "4.5.15 / 4.6.14", "FactWatches": "4.5.12 / 4.6.11",
    "FactCashBalances": "4.5.9 / 4.6.8", "FactHoldings": "4.5.10 / 4.6.9",
    "FactMarketHistory": "4.5.11 / 4.6.10", "DimTrade": "4.5.8 / 4.6.7",
    "DImessages": "7.2–7.4",
}

def audit(table, attr, where="", aggregate=False):
    value = "SUM(Value)" if aggregate else "Value"
    return f"(SELECT {value} FROM Audit WHERE DataSet='{table}' AND Attribute='{attr}' {where})"


def validation(table, batch, kind="Row count"):
    return (f"(SELECT CAST(MessageData AS SIGNED) FROM DImessages WHERE BatchID={batch}"
            f" AND MessageType='Validation' AND MessageSource='{table}' AND MessageText='{kind}')")


def metric(label, expected, actual):
    return Query(label, ("expected", "actual"), f"SELECT {expected} AS expected, {actual} AS actual")


def comparison(label, operator, data):
    values = data.get(label, {})
    expected, actual = values.get("expected"), values.get("actual")
    if expected is None or actual is None:
        return dict(comparison=operator, finding=f"Appendix A compares observed {operator} expected; numeric evidence unavailable.")
    delta = Decimal(actual) - Decimal(expected)
    rule = {"=": delta == 0, ">": delta > 0, ">=": delta >= 0, "<=": delta <= 0}[operator]
    return dict(expected=expected, actual=actual, difference=int(delta) if delta == int(delta) else str(delta),
                comparison=operator, comparison_holds_in_probe=rule,
                finding=f"Appendix A compares observed {operator} expected.")


def count_plan(table, batch):
    where = f"AND BatchID={batch}"
    cumulative = f"AND BatchID<={batch}"
    observed = f"(SELECT COUNT(*) FROM {table} WHERE BatchID={batch})"
    label = f"{table} batch {batch if batch is not None else 'global'} Appendix A comparison"
    queries, explain = [], None
    rule = "="
    if table == "DimCustomer" and batch in (1, 2, 3):
        expected = " + ".join(audit(table, a, where) for a in ("C_NEW", "C_INACT", "C_UPDCUST"))
        expected += " - " + audit(table, "C_ID_HIST", where)
        rule = ">="
        queries.append(Query(f"DimCustomer batch {batch} Audit counters",
                             ("C_NEW", "C_INACT", "C_UPDCUST", "C_ID_HIST"),
                             "SELECT " + ", ".join(audit(table, a, where) for a in
                                                   ("C_NEW", "C_INACT", "C_UPDCUST", "C_ID_HIST"))))
        if batch == 1:
            queries.append(Query("Historical customer action grain",
                ("actions", "customers", "customer_days", "repeated_customer_days", "extra_actions"),
                """SELECT SUM(n), COUNT(DISTINCT C_ID), COUNT(*), SUM(n>1), SUM(n-1)
                   FROM (SELECT C_ID, DATE(ActionTS) AS day, COUNT(*) AS n
                         FROM tpcdi_stage.stg_cmg_customer
                         WHERE ActionType IN ('NEW','INACT','UPDCUST')
                         GROUP BY C_ID, DATE(ActionTS)) days"""))
            explain = partial(customer_consolidation, label)
    elif table == "DimAccount" and batch in (1, 2, 3):
        expected = " + ".join(audit(table, a, where) for a in ("CA_ADDACCT", "CA_CLOSEACCT", "CA_UPDACCT"))
        if batch == 1:
            expected += " + " + " + ".join(audit("DimCustomer", a, where) for a in ("C_NEW", "C_UPDCUST", "C_INACT"))
            expected += " - " + audit("DimCustomer", "C_ID_HIST", where)
        expected += " - " + audit(table, "CA_ID_HIST", where)
        rule = ">" if batch == 1 else ">="
    elif table in ("DimCompany", "DimSecurity") and batch in (1, 2, 3):
        expected = audit(table, "FW_CMP" if table == "DimCompany" else "FW_SEC", cumulative, True)
        observed = validation(table, batch)
        # Appendix A's company predicate is <= despite its "minimum" description.
        rule = "<=" if table == "DimCompany" else ">="
    elif table in ("FactWatches", "FactHoldings", "FactMarketHistory") and batch in (1, 2, 3):
        attrs = {"FactWatches": "WH_ACTIVE", "FactHoldings": "HH_RECORDS", "FactMarketHistory": "DM_RECORDS"}
        expected = audit(table, attrs[table], where)
        observed = f"{validation(table, batch)} - {validation(table, batch - 1)}"
    elif table == "DimTrade" and batch in (1, 2, 3):
        expected, observed = audit(table, "T_NEW", cumulative, True), validation(table, batch)
    elif table == "DimBroker" and batch is None:
        expected, observed = audit(table, "HR_BROKERS"), "(SELECT COUNT(*) FROM DimBroker)"
    elif table == "Financial" and batch is None:
        expected, observed = audit(table, "FW_FIN", aggregate=True), validation(table, 1)
    else:
        return None
    return Plan(CLAUSES[table], TRANSFORMS[table], (metric(label, expected, observed), *queries),
                explain or partial(comparison, label, rule))


def customer_consolidation(label, data):
    result = comparison(label, ">=", data)
    grain = data.get("Historical customer action grain", {})
    days, actions = grain.get("customer_days"), grain.get("actions")
    if (days is not None and actions is not None and result.get("actual") == days
            and result["difference"] < 0 and actions >= result["expected"]):
        result.update(status="DAILY_CONSOLIDATION_EXPLAINS_SHORTFALL",
                      finding=f"{actions} staged actions consolidate into {days} customer-days, "
                              "matching the warehouse. Clause 4.4.1.5 requires daily consolidation. "
                              "The row still fails the Appendix A minimum.")
    return result


def demo_key(alias, normalized=False):
    fields = [f"{alias}.{field}" for field in ("FirstName", "LastName", "AddressLine1", "AddressLine2", "PostalCode")]
    fields[3] = f"COALESCE({fields[3]},'')"
    if normalized:
        fields = [f"TRIM({field})" for field in fields]
    return "UPPER(CONCAT(" + ", ".join(fields) + "))"


def demographic_plan():
    fields = {"credit": ("CreditRating", "0"), "worth": ("NetWorth", "0"),
              "nameplate": ("MarketingNameplate", "''")}
    equal = {name: f"COALESCE(c.{col},{default})=COALESCE(p.{col},{default})"
             for name, (col, default) in fields.items()}
    full_match = " AND ".join(equal.values())
    # Partition both inputs by the Appendix key and its equality fields.
    # This counts all matching pairs, including duplicates, without enumerating
    # a computed-key customer × prospect join. UNION ALL preserves multiplicity.
    cte = f"""WITH candidates AS (
      SELECT c.SK_CustomerID, c.AgencyID, c.BatchID, {demo_key('c')} AS match_key,
        c.CreditRating, CAST(c.NetWorth AS DECIMAL(20,0)) AS NetWorth, c.MarketingNameplate, 0 AS prospect
      FROM DimCustomer c WHERE c.IsCurrent=1
      UNION ALL
      SELECT NULL, NULL, NULL, {demo_key('p')}, p.CreditRating,
        CAST(p.NetWorth AS DECIMAL(20,0)), p.MarketingNameplate, 1
      FROM Prospect p WHERE {demo_key('p')} IS NOT NULL
    ), matching AS (
      SELECT SK_CustomerID,AgencyID,BatchID,
        SUM(prospect) OVER (PARTITION BY match_key) AS key_pairs,
        SUM(prospect) OVER (PARTITION BY match_key, COALESCE(CreditRating,0),
                            COALESCE(NetWorth,0),COALESCE(MarketingNameplate,'')) AS audit_pairs,
        SUM(prospect) OVER (PARTITION BY match_key,CreditRating,NetWorth,MarketingNameplate) AS strict_pairs,
        SUM(prospect) OVER (PARTITION BY match_key,COALESCE(CreditRating,0)) AS credit_pairs,
        SUM(prospect) OVER (PARTITION BY match_key,COALESCE(NetWorth,0)) AS worth_pairs,
        SUM(prospect) OVER (PARTITION BY match_key,COALESCE(MarketingNameplate,'')) AS nameplate_pairs
      FROM candidates
    ), per_customer AS (
      SELECT SK_CustomerID,AgencyID,BatchID,key_pairs,audit_pairs,audit_pairs-strict_pairs AS coalesced_pairs,
        key_pairs-credit_pairs AS bad_credit,key_pairs-worth_pairs AS bad_worth,
        key_pairs-nameplate_pairs AS bad_nameplate
      FROM matching WHERE SK_CustomerID IS NOT NULL
    )"""
    label = "Demographic audit pair counts"
    probe = Query(label, ("expected", "actual", "assigned_without_key_match", "assigned_without_audit_match",
                          "unassigned_with_audit_match", "customers_with_duplicate_key_matches",
                          "customers_with_duplicate_audit_matches", "coalesced_equal_pairs",
                          "credit_mismatch_pairs", "net_worth_mismatch_pairs", "nameplate_mismatch_pairs"),
        cte + """
        SELECT COUNT(AgencyID), SUM(audit_pairs), SUM(AgencyID IS NOT NULL AND key_pairs=0),
          SUM(AgencyID IS NOT NULL AND audit_pairs=0), SUM(AgencyID IS NULL AND audit_pairs>0),
          SUM(key_pairs>1), SUM(audit_pairs>1), SUM(coalesced_pairs),
          SUM(bad_credit), SUM(bad_worth), SUM(bad_nameplate)
        FROM per_customer""")
    # AgencyID is a diagnostic join only. Appendix A uses the concatenated key.
    identity_fields = ("FirstName", "LastName", "AddressLine1", "AddressLine2", "PostalCode")
    divergent = f"NOT ({demo_key('c')}<=>{demo_key('p')})"
    trimmed = f"{demo_key('c', True)}={demo_key('p', True)}"
    field_counts = ", ".join(
        f"SUM(IF(p.AgencyID IS NOT NULL AND ({divergent}) AND {trimmed},"
        f" NOT (BINARY COALESCE(c.{col},'')<=>BINARY COALESCE(p.{col},'')),0))"
        for col in identity_fields
    )
    agency = Query("Assigned AgencyID checks", ("missing_prospect", "binary_key_difference", "trim_can_match",
                                               "assigned_credit_differences", "assigned_net_worth_differences",
                                               "assigned_nameplate_differences", "older_customer_batch",
                                               *(f"trim_candidate_{col}" for col in identity_fields)),
        f"""SELECT COUNT(*)-COUNT(p.AgencyID),
            SUM(p.AgencyID IS NOT NULL AND NOT (BINARY {demo_key('c')}<=>BINARY {demo_key('p')})),
            SUM(p.AgencyID IS NOT NULL AND ({divergent}) AND {trimmed}),
            {', '.join(f'SUM(p.AgencyID IS NOT NULL AND NOT ({expr}))' for expr in equal.values())},
            SUM(p.AgencyID IS NOT NULL AND c.BatchID<p.BatchID AND NOT ({full_match})),
            {field_counts}
          FROM DimCustomer c LEFT JOIN Prospect p ON c.AgencyID=p.AgencyID
          WHERE c.IsCurrent=1 AND c.AgencyID IS NOT NULL""")
    examples = Query("Demographic examples by surrogate key", (), cte + """
        SELECT SK_CustomerID, BatchID, AgencyID IS NOT NULL AS assigned,
          key_pairs, audit_pairs, bad_credit, bad_worth, bad_nameplate
        FROM per_customer WHERE audit_pairs<>(AgencyID IS NOT NULL)
        ORDER BY SK_CustomerID LIMIT 20""", automatic=False)
    return Plan("4.5.4 / 4.6.4 / 4.6.14", TRANSFORMS["DimCustomer"], (probe, agency, examples),
                partial(explain_demographics, label))


def explain_demographics(label, data):
    result = comparison(label, "=", data)
    values = data.get(label, {})
    if not values or "unavailable" in values:
        return result
    groups = {key: values[key] for key in ("assigned_without_audit_match", "unassigned_with_audit_match",
                                            "customers_with_duplicate_audit_matches") if values.get(key)}
    if groups:
        result.update(status="DEMOGRAPHIC_JOIN_IMBALANCE",
                      finding="Appendix A compares global joined pair count with assigned current customers. "
                              "The observed groups explain where that equality can gain or lose pairs; "
                              "the field-level and AgencyID checks narrow down why.",
                      contributing_groups=groups)
    agency = data.get("Assigned AgencyID checks", {})
    trim = agency.get("trim_can_match")
    if (trim and result.get("difference") == -trim and values.get("assigned_without_key_match") == trim
            and values.get("assigned_without_audit_match") == trim
            and not values.get("unassigned_with_audit_match")
            and not values.get("customers_with_duplicate_audit_matches")
            and all(agency.get(field) == 0 for field in ("assigned_credit_differences",
                    "assigned_net_worth_differences", "assigned_nameplate_differences"))):
        result.update(status="DEMOGRAPHIC_KEY_WHITESPACE_EXPLAINS_SHORTFALL",
                      finding=f"{trim} assigned current customers have no Appendix key match. Their assigned "
                              "Prospect keys match after trimming whitespace and all three demographic "
                              "values agree. Each missing pair accounts for one row of the audit shortfall.")
    return result


def dob_plan(batch):
    cutoff = f"(SELECT Date FROM Audit WHERE DataSet='Batch' AND Attribute='LastDay' AND BatchID={batch})"
    old = audit("DimCustomer", "C_DOB_TO", f"AND BatchID={batch}")
    young = audit("DimCustomer", "C_DOB_TY", f"AND BatchID={batch}")
    label = f"DOB Batch {batch} Appendix A comparison"
    alerts = f"(SELECT COUNT(*) FROM DImessages WHERE BatchID={batch} AND MessageType='Alert' AND MessageText='DOB out of range')"
    queries = [metric(label, f"{old}+{young}", alerts),
               Query(f"DOB Batch {batch} Audit counters and dates", ("C_DOB_TO", "C_DOB_TY", "batch_date", "cutoff"),
                     f"SELECT {old}, {young}, {cutoff}, DATE_SUB({cutoff}, INTERVAL 100 YEAR)")]
    source_probe = None
    if batch in (2, 3):
        queries.append(Query(f"DOB Batch {batch} staged calendar comparison", ("rows", "C_DOB_TO", "C_DOB_TY"),
            f"""SELECT COUNT(*), SUM(CAST(C_DOB AS DATE)<DATE_SUB({cutoff},INTERVAL 100 YEAR)),
                SUM(CAST(C_DOB AS DATE)>{cutoff}) FROM tpcdi_stage.p11_b{batch}_customer"""))
        source_probe = lambda root: check_dob(root / f"Batch{batch}", batch)
    return Plan("4.6.4.5" if batch > 1 else "4.5.4", TRANSFORMS["DimCustomer"], tuple(queries),
                partial(explain_dob, label, batch), source_probe)


def explain_dob(label, batch, data):
    result = comparison(label, "=", data)
    local = data.get("local_source", {})
    staged = data.get(f"DOB Batch {batch} staged calendar comparison", {})
    counters = data.get(f"DOB Batch {batch} Audit counters and dates", {})
    keys = ("C_DOB_TO", "C_DOB_TY")
    if local.get("agrees") is False or (
        staged.get("rows") and all(staged.get(k) is not None and counters.get(k) is not None for k in keys)
        and any(staged[k] != counters[k] for k in keys)
    ):
        result.update(status="SOURCE_RULE_AUDIT_DISAGREEMENT",
                      finding="Calendar-rule counts differ from generator counters. This proves a disagreement "
                              "for the inspected input, but does not establish the generator's internal cause.")
    return result


def watch_plan(batch):
    table = f"tpcdi_stage.p11_b{batch}_watchhistory"
    label = f"Batch {batch} watch staging references"
    missing_customer = """NOT EXISTS (SELECT 1 FROM DimCustomer c
          WHERE c.CustomerID=CAST(w.W_C_ID AS UNSIGNED) AND c.IsCurrent=1)"""
    missing_security = """NOT EXISTS (SELECT 1 FROM DimSecurity s
          WHERE s.Symbol=w.W_S_SYMB AND s.IsCurrent=1)"""
    query = Query(label, ("events", "activations", "cancellations", "missing_customer", "missing_security",
                        "missing_customer_not_staged_insert"),
        f"""SELECT COUNT(*), SUM(w.W_ACTION='ACTV'), SUM(w.W_ACTION='CNCL'),
           SUM({missing_customer}), SUM({missing_security}),
           SUM(({missing_customer}) AND NOT EXISTS (
               SELECT 1 FROM tpcdi_stage.p11_b{batch}_customer x
               WHERE x.CDC_FLAG='I' AND CAST(x.C_ID AS UNSIGNED)=CAST(w.W_C_ID AS UNSIGNED)))
         FROM {table} w""")
    examples = Query(f"Batch {batch} unresolved symbols", (), f"""
        SELECT w.W_S_SYMB,w.W_ACTION,COUNT(*) FROM {table} w
        WHERE NOT EXISTS (SELECT 1 FROM DimSecurity s WHERE s.Symbol=w.W_S_SYMB AND s.IsCurrent=1)
        GROUP BY w.W_S_SYMB,w.W_ACTION ORDER BY COUNT(*) DESC LIMIT 20""", False)
    pairs = Query(f"Batch {batch} repeated watch episodes", ("pairs_with_multiple_activations",
        "pairs_with_multiple_cancellations", "pairs_with_no_staged_activation"),
        f"""SELECT SUM(a>1),SUM(c>1),SUM(a=0 AND c>0) FROM (
            SELECT SUM(W_ACTION='ACTV') AS a,SUM(W_ACTION='CNCL') AS c
            FROM {table} GROUP BY W_C_ID,W_S_SYMB) episodes""", False)
    return Plan(CLAUSES["FactWatches"], TRANSFORMS["FactWatches"], (query, examples, pairs),
                partial(explain_watches, label))


def explain_watches(label, data):
    values = data.get(label, {})
    return dict(status="UNRESOLVED_WATCH_REFERENCES" if values.get("missing_security") or
                values.get("missing_customer") else "INSUFFICIENT_EVIDENCE",
                finding="These lookups see committed state. After rollback, a missing current customer may "
                        "have been inserted inside the failed batch. Cancellations without staged activations "
                        "can close watches opened in earlier batches.")


def trade_dates(batch):
    def boundary(number, attr):
        return f"(SELECT Date FROM Audit WHERE DataSet='Batch' AND Attribute='{attr}' AND BatchID={number})"

    start, end, historical = boundary(batch, "FirstDay"), boundary(batch, "LastDay"), boundary(1, "FirstDay")
    return Query(f"DimTrade Batch {batch} date reasons", ("rows", "open_outside", "closed_outside",
                                                        "close_before_create", "missing_calendar"),
        f"""SELECT COUNT(*),
          SUM(t.SK_CloseDateID IS NULL AND (cr.DateValue > {end} OR
              cr.DateValue < CASE WHEN t.Type LIKE 'Limit%' THEN {historical} ELSE {start} END)),
          SUM(t.SK_CloseDateID IS NOT NULL AND (cl.DateValue > {end} OR cl.DateValue < {start})),
          SUM(t.SK_CloseDateID < t.SK_CreateDateID),
          SUM(cr.SK_DateID IS NULL OR (t.SK_CloseDateID IS NOT NULL AND cl.SK_DateID IS NULL))
          FROM DimTrade t LEFT JOIN DimDate cr ON t.SK_CreateDateID=cr.SK_DateID
          LEFT JOIN DimDate cl ON t.SK_CloseDateID=cl.SK_DateID WHERE t.BatchID={batch}""")


KEYS = {"DimAccount": ("AccountID", "SK_AccountID"), "DimCustomer": ("CustomerID", "SK_CustomerID"),
        "DimCompany": ("CompanyID", "SK_CompanyID"), "DimSecurity": ("Symbol", "SK_SecurityID"),
        "DimBroker": ("BrokerID", "SK_BrokerID"), "DimTrade": ("TradeID", "TradeID")}
REFERENCES = {"SK_AccountID": "DimAccount", "SK_BrokerID": "DimBroker", "SK_CompanyID": "DimCompany",
              "SK_CustomerID": "DimCustomer", "SK_SecurityID": "DimSecurity",
              "CurrentTradeID": "DimTrade"}


def investigations(name, batch, completed):
    table, _, check = name.partition(" ")
    if check == "row count":
        plan = count_plan(table, batch)
        if plan:
            return plan
    if name == "DimCustomer demographic fields":
        return demographic_plan()
    if name == "DimCustomer age range alerts" and batch in (1, 2, 3):
        return dob_plan(batch)
    if name == "FactWatches staging references":
        return watch_plan(3 if completed == 2 else 2)
    if name == "FactWatches active watches" and batch in (1, 2, 3):
        label = f"FactWatches batch {batch} cumulative watch events"
        expected = audit("FactWatches", "WH_RECORDS", f"AND BatchID<={batch}", True)
        actual = f"{validation('FactWatches', batch)} + {validation('FactWatches', batch, 'Inactive watches')}"
        return Plan(CLAUSES[table], TRANSFORMS[table], (metric(label, expected, actual),),
                    partial(comparison, label, "="))
    if name == "DimTrade date check" and batch in (1, 2, 3):
        return Plan("4.6.7.2", TRANSFORMS[table], (trade_dates(batch),))
    for prefix, joined in (("Batch row count: ", False), ("Batch joined row count: ", True)):
        if name.startswith(prefix) and batch in (1, 2, 3):
            source = name.removeprefix(prefix)
            if source not in TRANSFORMS and source not in {
                "DimDate", "DimTime", "Industry", "StatusType", "TaxRate", "TradeType"
            }:
                break
            expected = validation(source, batch, "Row count joined") if joined else validation(source, batch - 1)
            label = f"{source} batch {batch} validation comparison"
            return Plan("7.4", TRANSFORMS.get(source), (metric(label, expected, validation(source, batch)),),
                        partial(comparison, label, "=" if joined else ">="))
    if name.startswith("Data visibility ") or table == "DImessages":
        return Plan("7.2–7.4", TRANSFORMS["DImessages"], (
            Query("Checkpoint and observer inventory", (), """
                SELECT BatchID,MessageType,MessageText,COUNT(*) AS messages,
                       COUNT(DISTINCT MessageDateAndTime) AS timestamps
                FROM DImessages WHERE MessageType IN ('PCR','Validation','Visibility_1','Visibility_2')
                GROUP BY BatchID,MessageType,MessageText ORDER BY 1,2,3""", False),))
    if table in KEYS and "distinct keys" in check:
        key = KEYS[table][1]
        return Plan("4.4.1", TRANSFORMS[table], (Query(f"{table} key multiplicity",
            ("rows", "distinct_keys"), f"SELECT COUNT(*),COUNT(DISTINCT {key}) FROM {table}"),))
    if table in KEYS and table != "DimTrade" and check.lower() in (
        "overlap", "consolidation", "iscurrent", "enddate", "end of time"
    ):
        natural, surrogate = KEYS[table]
        return Plan("4.4.1", TRANSFORMS[table], (Query(f"{table} temporal interval checks",
            ("overlaps", "empty_or_reversed", "current_flag_inconsistent"),
            f"""SELECT SUM(previous_end>EffectiveDate),SUM(EndDate<=EffectiveDate),
                     SUM(IsCurrent<>(EndDate='9999-12-31'))
                FROM (
                  SELECT EffectiveDate,EndDate,IsCurrent,
                    MAX(EndDate) OVER (PARTITION BY {natural} ORDER BY EffectiveDate,{surrogate}
                        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS previous_end
                  FROM {table}) versions"""),))
    if table in TRANSFORMS and check in REFERENCES:
        target = REFERENCES[check]
        key = KEYS[target][1]
        # Column names only come from the known audit labels and schema.
        return Plan(CLAUSES[table], TRANSFORMS[table], (Query(f"{table}.{check} missing key",
            ("missing_references",), f"""SELECT COUNT(*) FROM {table} f
             LEFT JOIN {target} d ON f.{check}=d.{key}
             WHERE f.{check} IS NOT NULL AND d.{key} IS NULL""", False),))
    if table in TRANSFORMS and check.lower() == "batches":
        return Plan(CLAUSES[table], TRANSFORMS[table], (Query(f"{table} batch inventory", (),
            f"SELECT BatchID,COUNT(*) FROM {table} GROUP BY BatchID ORDER BY BatchID", False),))
    return Plan(CLAUSES.get(table), TRANSFORMS.get(table))
