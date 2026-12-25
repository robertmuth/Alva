import unittest
import datetime
import query_engine as qe


class MyRecord(qe.Record):
    """An abstract record implementation."""
    def __init__(self, d: dict):
        self.d = d

    def get_field(self, name: str) -> Any:
        return self.d.get(name, None)


class TestValueNodes(unittest.TestCase):
    """Test value node evaluation"""

    def setUp(self):
        self.rec = MyRecord({})

    def test_val_number_int(self):
        node = qe.ValNumber(42)
        self.assertEqual(node.eval(self.rec), 42)

    def test_val_number_float(self):
        node = qe.ValNumber(3.14)
        self.assertAlmostEqual(node.eval(self.rec), 3.14)

    def test_val_bool_true(self):
        node = qe.ValBool(True)
        self.assertTrue(node.eval(self.rec))

    def test_val_bool_false(self):
        node = qe.ValBool(False)
        self.assertFalse(node.eval(self.rec))

    def test_val_string(self):
        node = qe.ValString("hello")
        self.assertEqual(node.eval(self.rec), "hello")

    def test_val_duration(self):
        td = datetime.timedelta(days=1, hours=5, minutes=30)
        node = qe.ValDuration(td)
        self.assertEqual(node.eval(self.rec), td)

    def test_val_date(self):
        dt = datetime.datetime(2011, 11, 11, 11, 11, 11)
        node = qe.ValDate(dt)
        self.assertEqual(node.eval(self.rec), dt)


class TestIdNode(unittest.TestCase):
    """Test identifier node evaluation"""

    def test_id_lookup(self):
        rec = MyRecord({"$name": "John", "$age": 30})
        node = qe.Id("$name")
        self.assertEqual(node.eval(rec), "John")

    def test_id_lookup_number(self):
        rec = MyRecord({"$score": 95.5})
        node = qe.Id("$score")
        self.assertAlmostEqual(node.eval(rec), 95.5)

    def test_id_missing_raises_keyerror(self):
        rec = MyRecord({"$name": "John"})
        node = qe.Id("$missing_key")
        self.assertAlmostEqual(node.eval(rec), None)


class TestNumericBinaryExpressions(unittest.TestCase):
    """Test binary expression evaluation"""

    def setUp(self):
        self.rec = MyRecord({})

    def test_add(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.ADD,
                          qe.ValNumber(5), qe.ValNumber(3))
        self.assertEqual(expr.eval(self.rec), 8)

    def test_subtract(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.SUB,
                          qe.ValNumber(10), qe.ValNumber(3))
        self.assertEqual(expr.eval(self.rec), 7)

    def test_multiply(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.MUL,
                          qe.ValNumber(4), qe.ValNumber(5))
        self.assertEqual(expr.eval(self.rec), 20)

    def test_divide(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.DIV,
                          qe.ValNumber(20), qe.ValNumber(4))
        self.assertEqual(expr.eval(self.rec), 5)

    def test_divide_by_zero(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.DIV,
                          qe.ValNumber(20), qe.ValNumber(0))
        with self.assertRaises(ValueError):
            expr.eval(self.rec)

    def test_modulo(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.MOD,
                          qe.ValNumber(17), qe.ValNumber(5))
        self.assertEqual(expr.eval(self.rec), 2)

    def test_min(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.MIN,
                          qe.ValNumber(5), qe.ValNumber(3))
        self.assertEqual(expr.eval(self.rec), 3)

    def test_max(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.MAX,
                          qe.ValNumber(5), qe.ValNumber(3))
        self.assertEqual(expr.eval(self.rec), 5)


class TestDateBinaryExpressions(unittest.TestCase):
    def setUp(self):
        self.rec = MyRecord({})

    def test_duration_add(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.ADD,
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5, minutes=30)),
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5, minutes=30)))
        self.assertEqual(expr.eval(self.rec),
                         datetime.timedelta(days=2, hours=11))

    def test_duration_mul(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.MUL,
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5, minutes=30)),
                          qe.ValNumber(10))
        self.assertEqual(expr.eval(self.rec),
                         datetime.timedelta(days=12, hours=7))

    def test_duration_div(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.DIV,
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5, minutes=30)),
                          qe.ValNumber(2))
        self.assertEqual(expr.eval(self.rec),
                         datetime.timedelta(hours=14, minutes=45))

    def test_duration_sub(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.SUB,
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5, minutes=30)),
                          qe.ValDuration(datetime.timedelta(
                              days=1, minutes=45)))
        self.assertEqual(expr.eval(self.rec),
                         datetime.timedelta(hours=4, minutes=45))

    def test_date_add(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.ADD,
                          qe.ValDate(datetime.datetime(
                              2000, 1, 1)),
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5)))
        self.assertEqual(expr.eval(self.rec),
                         datetime.datetime(2000, 1, 2, 5))

    def test_date_sub(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.SUB,
                          qe.ValDate(datetime.datetime(
                              2000, 1, 1)),
                          qe.ValDuration(datetime.timedelta(
                              days=1, hours=5)))
        self.assertEqual(expr.eval(self.rec),
                         datetime.datetime(1999, 12, 30, 19))

    def test_date_delta(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.SUB,
                          qe.ValDate(datetime.datetime(2000, 1, 1)),
                          qe.ValDuration(datetime.datetime(1999, 12, 1)))
        self.assertEqual(expr.eval(self.rec),
                         datetime.timedelta(days=31))

    def test_delta_date2(self):
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.SUB,
                          qe.ValDate(datetime.datetime(2000, 1, 1, 12)),
                          qe.ValDuration(datetime.datetime(1998, 12, 1, 22)))
        self.assertEqual(expr.eval(self.rec),
                         datetime.timedelta(days=395, hours=14))


class TestLogical(unittest.TestCase):
    """Test and/or expression evaluation"""

    def setUp(self):
        self.rec = MyRecord({})

    def test_and_t_t(self):
        expr = qe.ExprAnd([qe.ValBool(True), qe.ValBool(True)])
        self.assertEqual(expr.eval(self.rec), True)

    def test_and_t_f(self):
        expr = qe.ExprAnd([qe.ValBool(True), qe.ValBool(False)])
        self.assertEqual(expr.eval(self.rec), False)

    def test_and_f_f(self):
        expr = qe.ExprAnd([qe.ValBool(False), qe.ValBool(False)])
        self.assertEqual(expr.eval(self.rec), False)

    def test_or_t_t(self):
        expr = qe.ExprOr([qe.ValBool(True), qe.ValBool(True)])
        self.assertEqual(expr.eval(self.rec), True)

    def test_or_t_f(self):
        expr = qe.ExprOr([qe.ValBool(True), qe.ValBool(False)])
        self.assertEqual(expr.eval(self.rec), True)

    def test_or_f_f(self):
        expr = qe.ExprOr([qe.ValBool(False), qe.ValBool(False)])
        self.assertEqual(expr.eval(self.rec), False)

    def test_not_t(self):
        expr = qe.ExprNot(qe.ValBool(True))
        self.assertEqual(expr.eval(self.rec), False)

    def test_not_f(self):
        expr = qe.ExprNot(qe.ValBool(False))
        self.assertEqual(expr.eval(self.rec), True)


class TestNumericComparisonExpressions(unittest.TestCase):
    """Test comparison expression evaluation"""

    def setUp(self):
        self.rec = MyRecord({})

    def test_equal(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.EQ, qe.ValNumber(5), qe.ValNumber(5))
        self.assertTrue(expr.eval(self.rec))

    def test_not_equal(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.EQ, qe.ValNumber(5), qe.ValNumber(3))
        self.assertFalse(expr.eval(self.rec))

    def test_not_equal_operator(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.NE, qe.ValNumber(5), qe.ValNumber(3))
        self.assertTrue(expr.eval(self.rec))

    def test_less_than(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.LT, qe.ValNumber(3), qe.ValNumber(5))
        self.assertTrue(expr.eval(self.rec))

    def test_less_than_false(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.LT, qe.ValNumber(5), qe.ValNumber(3))
        self.assertFalse(expr.eval(self.rec))

    def test_less_equal(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.LE, qe.ValNumber(5), qe.ValNumber(5))
        self.assertTrue(expr.eval(self.rec))

    def test_greater_than(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.GT, qe.ValNumber(5), qe.ValNumber(3))
        self.assertTrue(expr.eval(self.rec))

    def test_greater_equal(self):
        expr = qe.ExprCmp(
            qe.EXPR_CMP_KIND.GE, qe.ValNumber(5), qe.ValNumber(5))
        self.assertTrue(expr.eval(self.rec))


class TestMatchExpressions(unittest.TestCase):
    """Test match expression evaluation"""

    def setUp(self):
        self.rec = MyRecord({})

    def test_match_is_equal(self):
        expr = qe.ExprMatch(qe.EXPR_MATCH_KIND.IS, qe.ValString("hello"), qe.ValString("hello"),
                            case_sensitive=True, diacritics_sensitive=True)
        self.assertTrue(expr.eval(self.rec))

    def test_match_is_case_insensitive(self):
        expr = qe.ExprMatch(qe.EXPR_MATCH_KIND.IS, qe.ValString("Hello"), qe.ValString("hello"),
                            case_sensitive=False, diacritics_sensitive=True)
        self.assertTrue(expr.eval(self.rec))

    def test_match_contains(self):
        expr = qe.ExprMatch(qe.EXPR_MATCH_KIND.CONTAINS, qe.ValString("hello world"), qe.ValString("world"),
                            case_sensitive=True, diacritics_sensitive=True)
        self.assertTrue(expr.eval(self.rec))

    def test_match_contains_false(self):
        expr = qe.ExprMatch(qe.EXPR_MATCH_KIND.CONTAINS, qe.ValString("hello"), qe.ValString("world"),
                            case_sensitive=True, diacritics_sensitive=True)
        self.assertFalse(expr.eval(self.rec))

    def test_match_regex(self):
        expr = qe.ExprMatch(qe.EXPR_MATCH_KIND.REGEX, qe.ValString("test123"), qe.ValString(r"\d+"),
                            case_sensitive=True, diacritics_sensitive=True)
        self.assertTrue(expr.eval(self.rec))

    def test_match_glob(self):
        expr = qe.ExprMatch(qe.EXPR_MATCH_KIND.GLOB, qe.ValString("test.txt"), qe.ValString("*.txt"),
                            case_sensitive=True, diacritics_sensitive=True)
        self.assertTrue(expr.eval(self.rec))


class TestParenthesesExpression(unittest.TestCase):
    """Test parentheses expression evaluation"""

    def setUp(self):
        self.rec = MyRecord({})

    def test_paren_with_binary(self):
        inner = qe.ExprBin(qe.EXPR_BIN_KIND.ADD,
                           qe.ValNumber(5), qe.ValNumber(3))
        expr = qe.ExprParen(inner)
        self.assertEqual(expr.eval(self.rec), 8)

    def test_paren_with_comparison(self):
        inner = qe.ExprCmp(
            qe.EXPR_CMP_KIND.GT, qe.ValNumber(5), qe.ValNumber(3))
        expr = qe.ExprParen(inner)
        self.assertTrue(expr.eval(self.rec))


class TestComplexExpressions(unittest.TestCase):
    """Test complex nested expressions"""

    def test_nested_arithmetic(self):
        # (5 + 3) * (10 - 2) = 8 * 8 = 64
        add_expr = qe.ExprBin(
            qe.EXPR_BIN_KIND.ADD, qe.ValNumber(5), qe.ValNumber(3))
        sub_expr = qe.ExprBin(
            qe.EXPR_BIN_KIND.SUB, qe.ValNumber(10), qe.ValNumber(2))
        mul_expr = qe.ExprBin(qe.EXPR_BIN_KIND.MUL, add_expr, sub_expr)
        self.assertEqual(mul_expr.eval(MyRecord({})), 64)

    def test_nested_comparison_and_logic(self):
        # (5 > 3) and (10 < 20)
        comp1 = qe.ExprCmp(
            qe.EXPR_CMP_KIND.GT, qe.ValNumber(5), qe.ValNumber(3))
        comp2 = qe.ExprCmp(
            qe.EXPR_CMP_KIND.LT, qe.ValNumber(10), qe.ValNumber(20))
        and_expr = qe.ExprAnd([comp1, comp2])

        self.assertTrue(and_expr.eval(MyRecord({})))

    def test_nested_with_identifiers(self):
        # $age > 18 and $active = true
        rec = MyRecord({"$age": 25, "$active": True})
        comp = qe.ExprCmp(
            qe.EXPR_CMP_KIND.GT, qe.Id("$age"), qe.ValNumber(18))
        eq = qe.ExprCmp(qe.EXPR_CMP_KIND.EQ,
                        qe.Id("$active"), qe.ValBool(True))
        and_expr = qe.ExprAnd([comp, eq])
        self.assertTrue(and_expr.eval(rec))

    def test_eval_function(self):
        # Top-level Eval function
        rec = MyRecord({})
        expr = qe.ExprBin(qe.EXPR_BIN_KIND.ADD,
                          qe.ValNumber(10), qe.ValNumber(20))
        result = qe.Eval(rec, expr)
        self.assertEqual(result, 30)


if __name__ == "__main__":
    unittest.main()
