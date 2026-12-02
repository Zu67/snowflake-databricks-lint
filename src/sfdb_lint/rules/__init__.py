from __future__ import annotations

from sfdb_lint.rules.base import Rule
from sfdb_lint.rules.ddl import (
    AutoincrementRule,
    CloneRule,
    ClusterByRule,
    CopyStageRule,
    DynamicTableRule,
    SequenceRule,
    TransientTableRule,
)
from sfdb_lint.rules.flatten import FlattenRule
from sfdb_lint.rules.functions import (
    ConvertTimezoneRule,
    DateAddRule,
    DateDiffRule,
    DivisionRule,
    EqualNullRule,
    HashRule,
    IffRule,
    LikeAnyRule,
    TimestampTzRule,
)
from sfdb_lint.rules.parse_error import ParseErrorRule
from sfdb_lint.rules.platform import (
    ConnectByRule,
    GeneratorRule,
    JavascriptUdfRule,
    ResultScanRule,
    SplitToTableRule,
    StreamRule,
    TaskRule,
    TimeTravelRule,
)
from sfdb_lint.rules.query import (
    IdentifierCaseRule,
    MergeRule,
    NullOrderingRule,
    QualifyRule,
    SelectTopRule,
    StarExcludeRule,
)
from sfdb_lint.rules.semi_structured import ObjectArrayConstructRule, VariantColonRule

# Order is the default evaluation order (stable, documented).
_RULE_CLASSES: tuple[type[Rule], ...] = (
    ParseErrorRule,
    FlattenRule,
    VariantColonRule,
    IffRule,
    DateAddRule,
    DateDiffRule,
    TimestampTzRule,
    QualifyRule,
    MergeRule,
    SequenceRule,
    AutoincrementRule,
    TransientTableRule,
    ClusterByRule,
    CopyStageRule,
    StreamRule,
    TaskRule,
    TimeTravelRule,
    IdentifierCaseRule,
    NullOrderingRule,
    DivisionRule,
    SelectTopRule,
    ObjectArrayConstructRule,
    SplitToTableRule,
    GeneratorRule,
    StarExcludeRule,
    ConvertTimezoneRule,
    CloneRule,
    ResultScanRule,
    ConnectByRule,
    HashRule,
    EqualNullRule,
    LikeAnyRule,
    DynamicTableRule,
    JavascriptUdfRule,
)


def all_rules() -> list[Rule]:
    return [cls() for cls in _RULE_CLASSES]


def rules_by_code() -> dict[str, Rule]:
    return {rule.code: rule for rule in all_rules()}
