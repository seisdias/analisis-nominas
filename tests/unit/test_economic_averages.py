"""Means use exact projected amounts and explicit units, never display strings."""
from decimal import Decimal, localcontext

from src.economic_averages import available_mean, category_means, selected_mean
from src.gross_breakdown import Basket, GrossProjection


def projection():
    return GrossProjection({}, {
        'ordinary': {'Variable': Basket((Decimal('100'),), True, currency='EUR'),
                     'Prorrata extras': Basket((Decimal('30'),), True, currency='EUR')},
        'bonus_same_month': {'Variable': Basket((Decimal('0'),), True, currency='EUR')},
        'missing': {},
        'unknown_unit': {'Variable': Basket((Decimal('900'),), True)},
        'incompatible': {'Variable': Basket((Decimal('700'),), True, currency='USD')},
        'overlap': {'Variable': Basket((Decimal('10'), Decimal('20')), False, currency='EUR')},
    }, {key: {} for key in ('ordinary', 'bonus_same_month', 'missing', 'unknown_unit', 'incompatible', 'overlap')})


def test_positive_zero_missing_and_exact_denominator():
    result = available_mean([Decimal('100'), Decimal('0'), None, Decimal('50')])
    assert result is not None
    assert result.numerator == 150 and result.divisor == 3
    assert result is not None
    assert result.display() == '50,00'
    assert available_mean([None]) is None


def test_category_mean_counts_documents_not_months_and_excludes_invalid_units():
    result = category_means(projection(), ('Variable',))['Variable']
    assert result is not None
    assert result.numerator == 100 and result.divisor == 2


def test_selection_uses_existing_subtotals_and_each_own_denominator():
    p = projection()
    one = selected_mean(p, ('Variable',), p.select(('Variable',)))
    both = selected_mean(p, ('Variable', 'Prorrata extras'), p.select(('Variable', 'Prorrata extras')))
    assert one is not None and both is not None
    assert one.display() == '50,00' and one.divisor == 2
    assert both.display() == '130,00' and both.divisor == 1
    assert selected_mean(p, (), p.select(())) is None
    proration = category_means(p, ('Prorrata extras',))['Prorrata extras']
    assert proration is not None and proration.divisor == 1


def test_single_scalar_can_have_mean_without_enabling_selected_subtotal():
    p = GrossProjection({}, {'a': {'IRPF': Basket((Decimal('12'),), False, currency='EUR')}}, {'a': {}})
    tax = category_means(p, ('IRPF',))['IRPF']
    assert tax is not None and tax.display() == '12,00'
    assert selected_mean(p, ('IRPF',), p.select(('IRPF',))) is None


def test_exact_mean_ignores_ambient_decimal_precision():
    with localcontext() as context:
        context.prec = 2
        result = available_mean([Decimal('123456.78'), Decimal('0.01')])
        assert result is not None
        assert result.numerator == Decimal('123456.79')
        assert result is not None
        assert result.display() == '61.728,40'


def test_original_reference_requires_authorized_identity_and_explicit_currency():
    from src.canonical.values import CurrencyCode, ExactDecimal
    from src.economic_averages import reference_mean

    def value(amount, currency):
        return {'gross': {'status': 'certified', 'amount': ExactDecimal(amount, 2), 'currency': currency}}
    docs = {'a': value(10000, CurrencyCode('EUR')), 'b': value(0, CurrencyCode('EUR')),
            'c': value(90000, None), 'd': value(40000, CurrencyCode('USD')),
            'blocked': value(99999, CurrencyCode('EUR'))}
    result = reference_mean(docs, {k: {} for k in ('a', 'b', 'c', 'd')}, 'gross')
    assert result is not None
    assert result.display() == '50,00' and result.divisor == 2
    assert reference_mean(docs, {}, 'gross') is None


def test_percentages_have_separate_denominator_including_zero():
    mean = available_mean([Decimal('0'), Decimal('15'), None])
    assert mean is not None and mean.display() == '7,50'


def test_currency_metadata_never_fills_missing_or_incompatible_components():
    from src.canonical.values import CanonicalValue, CurrencyCode, ExactDecimal, ValueState
    from src.gross_breakdown import explicit_currency

    valid = CanonicalValue(state=ValueState.PRESENT, value=ExactDecimal(0, 0), currency=CurrencyCode('EUR'))
    unknown = CanonicalValue(state=ValueState.UNKNOWN, currency=CurrencyCode('EUR'))
    foreign = CanonicalValue(state=ValueState.PRESENT, value=ExactDecimal(1, 0), currency=CurrencyCode('USD'))
    assert explicit_currency((valid,)) == 'EUR'
    assert explicit_currency((valid, unknown)) is None
    assert explicit_currency((valid, foreign)) is None
    assert explicit_currency((valid, None)) is None
    assert explicit_currency(()) is None
