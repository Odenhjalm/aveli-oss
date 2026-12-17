from io import BytesIO
import os
from pathlib import Path
import pytest
from PIL import Image
from backend.tests.test_special_offer_composite_rendered_facts import _facts
from backend.tests.test_special_offer_compositor_v2_runtime import _source,_textured_source_png_bytes
from app.services.special_offer_composite_rendered_facts_service import compute_composite_rendered_facts_hash as digest
from app.services import special_offer_hybrid_composite_service as hybrid


def terms(months):return dict(terms_version='education_package_v3',education_duration_months=months,included_membership_months=months)
def prices(amount=299000):return [dict(course_id='33333333-3333-3333-3333-333333333333',price_amount_cents=amount,price_currency='sek')]


def test_rendered_months_and_comparison_invalidate_but_legacy_remains_exact():
    base=_facts(price_amount_cents=199000)
    legacy=digest(**base)
    assert digest(**base,course_prices=prices())==legacy
    nine=digest(**base,**terms(9),course_prices=prices())
    twelve=digest(**base,**terms(12),course_prices=prices())
    changed=digest(**base,**terms(12),course_prices=prices(399000))
    assert len({legacy,nine,twelve,changed})==4
    with pytest.raises(ValueError):digest(**base,**terms(12),course_prices=[])
    with pytest.raises(ValueError):digest(**base,terms_version='unknown',course_prices=prices())


@pytest.mark.parametrize('months',[9,12])
def test_deterministic_image_renders_only_timeless_terms_never_an_amount(months,monkeypatch):
    lines=hybrid.education_commercial_lines(terms(months))
    assert lines==(('Ettårig utbildning' if months==12 else 'Utbildning i 9 månader')
                   +f' · Medlemskap ingår i {months} månader',)
    seen=[];original=hybrid._draw_education_commercial_facts
    def capture(overlay,facts):seen.append(facts);original(overlay,facts)
    monkeypatch.setattr(hybrid,'_draw_education_commercial_facts',capture)
    kw=dict(source_art_bytes=_textured_source_png_bytes((42,96,138)),
      sources=[_source('course',selected_position=1,group_position=1,color=(34,188,132))],
      product_title='Healing' if months==12 else 'Vit magi',product_tagline='Ett sammanhållet utbildningspaket',
      price_amount_cents=199000,price_currency='sek',education_terms=terms(months))
    data=hybrid.compose_special_offer_hybrid_image_bytes(**kw)
    assert hybrid.compose_special_offer_hybrid_image_bytes(**kw)==data and seen==[lines,lines]
    with Image.open(BytesIO(data)) as image:assert image.size==(1600,1000)
    if directory:=os.environ.get('EDUCATION_RENDER_OUTPUT_DIR'):
        Path(directory,f'composite-{months}-months.jpg').write_bytes(data)


def test_legacy_offer_has_no_fact_strip_and_invalid_terms_refuse():
    assert hybrid.education_commercial_lines(None)==()
    with pytest.raises(ValueError):
        hybrid.education_commercial_lines(dict(terms(12),included_membership_months=9))


def test_compositor_no_longer_accepts_course_prices_for_pixels():
    import inspect
    assert 'course_prices' not in inspect.signature(hybrid.compose_special_offer_hybrid_image_bytes).parameters
