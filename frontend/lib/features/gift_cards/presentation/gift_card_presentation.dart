import 'package:flutter/material.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_ribbon_painting.dart';

String giftPrice(int cents) {
  final whole = cents ~/ 100;
  final fractions = cents % 100;
  final digits = whole.toString().replaceAllMapped(
    RegExp(r'(\d)(?=(\d{3})+(?!\d))'),
    (match) => '${match[1]} ',
  );
  return fractions == 0
      ? '$digits kr'
      : '$digits,${fractions.toString().padLeft(2, '0')} kr';
}

String giftExpiry(DateTime date) {
  final swedish = date.toUtc().add(const Duration(hours: 1));
  return '${swedish.day}/${swedish.month} ${swedish.year} kl. ${swedish.hour.toString().padLeft(2, '0')}.${swedish.minute.toString().padLeft(2, '0')} (svensk tid)';
}

class GiftCardPresentation extends StatelessWidget {
  const GiftCardPresentation({
    super.key,
    required this.title,
    required this.subtitle,
    this.price,
    this.trioUnitCents,
    this.membershipMonths = 0,
    this.packageContents,
    this.code,
    this.expiresAt,
    this.offer,
  });
  factory GiftCardPresentation.offer({
    required GiftQuote quote,
    required GiftProductKind kind,
    required bool trio,
    SpecialOfferPackageView? package,
  }) {
    final course = kind == GiftProductKind.course;
    final contents = course ? 'kursen' : 'hela utbildningspaketet';
    final match =
        package != null &&
        package.item.priceQuote?.packageAmountCents == quote.amountCents &&
        package.item.educationFacts?.months == quote.includedMembershipMonths;
    final months = quote.includedMembershipMonths;
    return GiftCardPresentation(
      title: quote.title!,
      subtitle: trio
          ? 'Tre personer får var sitt presentkort till $contents.'
          : 'Ett presentkort till $contents.',
      price: giftPrice(trio ? quote.trioAmountCents! : quote.amountCents!),
      trioUnitCents: trio ? quote.amountCents : null,
      membershipMonths: months,
      packageContents: match
          ? _GiftPackageContents(view: package, quantity: trio ? 3 : 1)
          : null,
      offer: GiftOfferSummary(
        headline: trio ? 'Ta med två vänner i jul' : null,
        greeting: 'En julklapp att växa med.',
        badge: trio ? 'Tre för två' : null,
        note: trio ? 'Gäller till och med nyårsafton' : null,
        heading: trio ? 'Var och en får' : 'Mottagaren får',
        points: [
          GiftOfferPoint(
            icon: Icons.auto_stories_outlined,
            title: course
                ? 'Kursen ${quote.title!}'
                : 'Hela utbildningspaketet',
            detail: match ? _packageScope(package) : null,
          ),
          if (months > 0)
            GiftOfferPoint(
              icon: Icons.favorite_border_rounded,
              title:
                  '${months == 1 ? 'En månads' : '$months månaders'} medlemskap i Aveli',
              detail: 'Från inlösen. Ingen ny prenumeration startas.',
            ),
          const GiftOfferPoint(
            icon: Icons.redeem_rounded,
            title: 'En egen kod',
            detail:
                'Gäller i 12 månader från köpet och löses in på mottagarens eget Aveli-konto.',
          ),
        ],
      ),
    );
  }

  final String title;
  final String subtitle;
  final String? price;
  final int? trioUnitCents;
  final int membershipMonths;
  final Widget? packageContents;
  final String? code;
  final DateTime? expiresAt;

  final GiftOfferSummary? offer;

  @override
  Widget build(BuildContext context) =>
      offer == null ? _plainCard() : _FestiveOfferCard(card: this);

  List<Widget> _priceLines({required bool festive}) => [
    if (packageContents != null) packageContents!,
    if (trioUnitCents case final unit?) ...[
      const Divider(height: 28, color: Color(0xFFE0CDB1)),
      const Text('Tre presentkort var för sig', style: TextStyle(fontSize: 13)),
      Text(
        '3 × ${giftPrice(unit)} = ${giftPrice(unit * 3)}',
        style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w400),
      ),
      const SizedBox(height: 6),
      Text(
        'Det tredje presentkortet ingår · −${giftPrice(unit)}',
        style: const TextStyle(
          fontSize: 13,
          color: Color(0xFF822A40),
          fontWeight: FontWeight.w400,
        ),
      ),
    ],
    if (price != null) ...[
      const SizedBox(height: 16),
      Text(
        trioUnitCents == null ? price! : 'Att betala ${price!}',
        style: festive
            ? const TextStyle(
                fontFamily: 'PlayfairDisplay',
                fontFeatures: _liningFigures,
                fontSize: 24,
                height: 1.2,
                fontWeight: FontWeight.w400,
                color: Color(0xFF7A1B31),
              )
            : const TextStyle(fontSize: 16, fontWeight: FontWeight.w400),
      ),
    ],
  ];

  Widget _plainCard() => Container(
    decoration: BoxDecoration(
      color: const Color(0xFFFFFAEE),
      borderRadius: BorderRadius.circular(22),
      border: Border.all(color: const Color(0xFFE4CAA0)),
      boxShadow: [
        BoxShadow(
          color: const Color(0xFF5D2132).withValues(alpha: 0.10),
          blurRadius: 24,
          offset: const Offset(0, 8),
        ),
      ],
    ),
    clipBehavior: Clip.antiAlias,
    child: CustomPaint(
      painter: const _ParcelRibbonPainter(),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(22, 42, 48, 24),
        child: DefaultTextStyle.merge(
          style: const TextStyle(color: Color(0xFF4B2530)),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text(
                'PRESENTKORT FRÅN AVELI',
                style: TextStyle(
                  fontSize: 11,
                  letterSpacing: 1.8,
                  fontWeight: FontWeight.w400,
                  color: Color(0xFF875636),
                ),
              ),
              const SizedBox(height: 10),
              Semantics(
                header: true,
                child: Text(
                  title,
                  style: const TextStyle(
                    fontFamily: 'PlayfairDisplay',
                    fontWeight: FontWeight.w400,
                    fontSize: 25,
                    height: 1.2,
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Text(subtitle, style: const TextStyle(fontSize: 14, height: 1.5)),
              if (membershipMonths > 0) ...[
                const SizedBox(height: 6),
                Text(
                  'Varje kod ger ${membershipMonths == 1 ? 'en månads' : '$membershipMonths månaders'} medlemskap från inlösen. Ingen ny prenumeration startas.',
                  style: const TextStyle(fontSize: 14, height: 1.5),
                ),
              ],
              ..._priceLines(festive: false),
              if (code != null) ...[
                const SizedBox(height: 22),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.7),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: const Color(0xFFE4CAA0)),
                  ),
                  child: SelectableText(
                    code!,
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      fontFamily: 'NotoSans',
                      letterSpacing: 1.2,
                      fontWeight: FontWeight.w400,
                      fontSize: 16,
                      height: 1.5,
                    ),
                  ),
                ),
              ],
              if (expiresAt != null) ...[
                const SizedBox(height: 14),
                Text(
                  'Giltigt till ${giftExpiry(expiresAt!)}',
                  style: const TextStyle(fontSize: 12),
                ),
              ],
            ],
          ),
        ),
      ),
    ),
  );
}

@immutable
class GiftOfferSummary {
  const GiftOfferSummary({
    required this.heading,
    required this.points,
    this.headline,
    this.greeting,
    this.badge,
    this.note,
  });

  final String? headline;
  final String heading;
  final List<GiftOfferPoint> points;
  final String? greeting;
  final String? badge;
  final String? note;
}

@immutable
class GiftOfferPoint {
  const GiftOfferPoint({required this.icon, required this.title, this.detail});
  final IconData icon;
  final String title;
  final String? detail;
}

String? _packageScope(SpecialOfferPackageView view) {
  final courses = view.item.includedCourses.isNotEmpty
      ? view.item.includedCourses.length
      : view.item.includedCourseCount;
  final lessons = view.includedLessonCount;
  final exercises = view.includedExerciseCount;
  final activity = [
    if (lessons > 0) '$lessons ${lessons == 1 ? 'lektion' : 'lektioner'}',
    if (exercises > 0) '$exercises ${exercises == 1 ? 'övning' : 'övningar'}',
  ].join(' och ');
  final scope = [
    if (courses > 0) '$courses ${courses == 1 ? 'kurs' : 'kurser'}',
    if (activity.isNotEmpty) activity,
  ].join(' med ');
  return scope.isEmpty ? null : scope;
}

const _cream = Color(0xFFFFFAEE);
const _ink = Color(0xFF4B2530);
const _gold = Color(0xFFE8C77D);
const _paleGold = Color(0xFFFFE7AF);
const _liningFigures = [FontFeature.liningFigures()];

class _FestiveOfferCard extends StatelessWidget {
  const _FestiveOfferCard({required this.card});
  final GiftCardPresentation card;

  @override
  Widget build(BuildContext context) {
    final offer = card.offer!;
    return Container(
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [_cream, Color(0xFFFFF3DC)],
        ),
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: const Color(0xFFE4CAA0)),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF5D2132).withValues(alpha: 0.16),
            blurRadius: 28,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      clipBehavior: Clip.antiAlias,
      child: DefaultTextStyle.merge(
        style: const TextStyle(color: _ink),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            CustomPaint(
              painter: const _FestiveLidPainter(),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(22, 24, 76, 38),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'PRESENTKORT FRÅN AVELI',
                      style: TextStyle(
                        fontSize: 11,
                        letterSpacing: 1.8,
                        fontWeight: FontWeight.w400,
                        color: _paleGold,
                      ),
                    ),
                    const SizedBox(height: 10),
                    Semantics(
                      header: true,
                      child: Text(
                        offer.headline ?? card.title,
                        style: const TextStyle(
                          fontFamily: 'PlayfairDisplay',
                          fontFeatures: _liningFigures,
                          fontWeight: FontWeight.w400,
                          fontSize: 26,
                          height: 1.2,
                          color: Color(0xFFFFF8E8),
                        ),
                      ),
                    ),
                    if (offer.headline != null) ...[
                      const SizedBox(height: 8),
                      Text(
                        card.title,
                        style: const TextStyle(
                          fontFamily: 'PlayfairDisplay',
                          fontFeatures: _liningFigures,
                          fontStyle: FontStyle.italic,
                          fontSize: 17,
                          height: 1.3,
                          color: _paleGold,
                        ),
                      ),
                    ],
                    const SizedBox(height: 10),
                    Text(
                      card.subtitle,
                      style: const TextStyle(
                        fontSize: 14,
                        height: 1.5,
                        color: Color(0xFFFFEFDC),
                      ),
                    ),
                    if (offer.badge != null || offer.note != null) ...[
                      const SizedBox(height: 14),
                      Wrap(
                        spacing: 10,
                        runSpacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          if (offer.badge case final badge?)
                            DecoratedBox(
                              decoration: BoxDecoration(
                                gradient: const LinearGradient(
                                  colors: [_gold, Color(0xFFF7E3B0)],
                                ),
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 12,
                                  vertical: 4,
                                ),
                                child: Text(
                                  badge.toUpperCase(),
                                  style: const TextStyle(
                                    fontSize: 11.5,
                                    letterSpacing: 1.2,
                                    fontWeight: FontWeight.w700,
                                    color: Color(0xFF5A1022),
                                  ),
                                ),
                              ),
                            ),
                          if (offer.note case final note?)
                            Text(
                              note,
                              style: const TextStyle(
                                fontSize: 13,
                                color: _paleGold,
                              ),
                            ),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(22, 26, 22, 24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (offer.greeting case final greeting?) ...[
                    Padding(
                      padding: const EdgeInsets.only(right: 68),
                      child: Text(
                        greeting,
                        style: const TextStyle(
                          fontFamily: 'PlayfairDisplay',
                          fontStyle: FontStyle.italic,
                          fontSize: 17,
                          height: 1.35,
                          color: Color(0xFF7A1B31),
                        ),
                      ),
                    ),
                    const SizedBox(height: 18),
                  ],
                  _SectionLabel(offer.heading),
                  const SizedBox(height: 12),
                  for (final point in offer.points) _OfferPointRow(point),
                  const SizedBox(height: 4),
                  const ExcludeSemantics(
                    child: SizedBox(
                      height: 34,
                      child: CustomPaint(painter: _SprigDividerPainter()),
                    ),
                  ),
                  const SizedBox(height: 4),
                  const _SectionLabel('Priset'),
                  ...card._priceLines(festive: true),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Text(
    text.toUpperCase(),
    semanticsLabel: text,
    style: const TextStyle(
      fontSize: 11,
      letterSpacing: 1.8,
      fontWeight: FontWeight.w400,
      color: Color(0xFF875636),
    ),
  );
}

class _OfferPointRow extends StatelessWidget {
  const _OfferPointRow(this.point);
  final GiftOfferPoint point;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ExcludeSemantics(
          child: Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              gradient: const RadialGradient(
                center: Alignment(-0.35, -0.4),
                radius: 0.95,
                colors: [Color(0xFFC04C59), Color(0xFF7A1B31)],
              ),
              border: Border.all(color: _gold, width: 1.2),
            ),
            child: Icon(point.icon, size: 17, color: const Color(0xFFFFF4DC)),
          ),
        ),
        const SizedBox(width: 13),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                point.title,
                style: const TextStyle(
                  fontFamily: 'PlayfairDisplay',
                  fontFeatures: _liningFigures,
                  fontSize: 17.5,
                  height: 1.3,
                  fontWeight: FontWeight.w400,
                ),
              ),
              if (point.detail case final detail?)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: Text(
                    detail,
                    style: const TextStyle(
                      fontSize: 13.5,
                      height: 1.45,
                      color: Color(0xFF6A474D),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ],
    ),
  );
}

class _GiftPackageContents extends StatelessWidget {
  const _GiftPackageContents({required this.view, required this.quantity});
  final SpecialOfferPackageView view;
  final int quantity;

  @override
  Widget build(BuildContext context) {
    final summary = view.item.valueSummary;
    final perPerson = summary?.separateTotalCents;
    final membership = summary?.membershipValueCents;
    final months = view.item.educationFacts?.months ?? 0;
    final prices = summary?.coursePricesCents ?? const <String, int>{};
    final courses = view.item.includedCourses;
    final itemized =
        perPerson != null &&
        membership != null &&
        months > 0 &&
        courses.isNotEmpty &&
        courses.length == prices.length &&
        courses.every((c) => prices.containsKey(c.courseId));
    return DefaultTextStyle.merge(
      style: const TextStyle(
        fontSize: 13,
        height: 1.5,
        fontWeight: FontWeight.w400,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SizedBox(height: 12),
          Text(itemized ? 'Ordinarie priser per person' : 'Kurser som ingår'),
          for (final course in courses)
            Text(
              itemized
                  ? '${course.title} · ${giftPrice(prices[course.courseId]!)}'
                  : course.title,
            ),
          if (itemized) ...[
            const SizedBox(height: 6),
            Text(
              'Medlemskap · $months × ${giftPrice(membership ~/ months)} = ${giftPrice(membership)}',
            ),
            Text(
              'Kurser och medlemskap för en person · ${giftPrice(perPerson)}',
            ),
            if (quantity > 1)
              Text(
                'För tre personer · 3 × ${giftPrice(perPerson)} = ${giftPrice(perPerson * quantity)}',
              ),
            if (quantity == 3 && summary?.giftTrioSavingText != null)
              Text(summary!.giftTrioSavingText!),
            if (quantity == 1 && summary?.savingText != null)
              Text(summary!.savingText!),
          ] else if (summary != null)
            Text(summary.calculationText),
        ],
      ),
    );
  }
}

class _ParcelRibbonPainter extends CustomPainter {
  const _ParcelRibbonPainter();

  @override
  void paint(Canvas canvas, Size size) {
    const band = 10.0;
    final knot = Offset(size.width - 30, 21);
    paintSatinBand(
      canvas,
      Rect.fromLTWH(knot.dx - band / 2, 0, band, size.height),
      GiftRibbonSatin.burgundy,
    );
    paintSatinBand(
      canvas,
      Rect.fromLTWH(0, knot.dy - band / 2, size.width, band),
      GiftRibbonSatin.burgundy,
    );
    paintGiftBow(canvas, knot, 26, GiftRibbonSatin.burgundy);
  }

  @override
  bool shouldRepaint(_ParcelRibbonPainter oldDelegate) => false;
}

Path _sparkle(Offset c, double r) => Path()
  ..moveTo(c.dx, c.dy - r)
  ..quadraticBezierTo(c.dx, c.dy, c.dx + r, c.dy)
  ..quadraticBezierTo(c.dx, c.dy, c.dx, c.dy + r)
  ..quadraticBezierTo(c.dx, c.dy, c.dx - r, c.dy)
  ..quadraticBezierTo(c.dx, c.dy, c.dx, c.dy - r)
  ..close();

class _FestiveLidPainter extends CustomPainter {
  const _FestiveLidPainter();

  static const _stars = [
    (0.07, 0.16, 4.5, 0.55),
    (0.31, 0.09, 3.0, 0.40),
    (0.56, 0.20, 5.0, 0.50),
    (0.74, 0.11, 3.5, 0.45),
    (0.66, 0.62, 3.0, 0.32),
    (0.47, 0.84, 3.5, 0.30),
  ];
  static const _snow = [
    (0.15, 0.36, 1.6, 0.35),
    (0.24, 0.72, 1.2, 0.28),
    (0.40, 0.30, 1.4, 0.30),
    (0.52, 0.55, 1.8, 0.26),
    (0.63, 0.36, 1.2, 0.34),
    (0.71, 0.80, 1.5, 0.28),
    (0.80, 0.44, 1.7, 0.32),
    (0.04, 0.62, 1.3, 0.30),
    (0.35, 0.92, 1.4, 0.24),
    (0.94, 0.24, 1.5, 0.34),
    (0.96, 0.70, 1.2, 0.28),
  ];

  @override
  void paint(Canvas canvas, Size size) {
    final lid = Offset.zero & size;
    canvas.drawRect(
      lid,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xFFA52C40), Color(0xFF7E1830), Color(0xFF651226)],
        ).createShader(lid),
    );
    canvas.drawRect(
      lid,
      Paint()
        ..shader = const RadialGradient(
          center: Alignment(-0.75, -1.0),
          radius: 1.1,
          colors: [Color(0x55FFC98A), Color(0x00FFC98A)],
        ).createShader(lid),
    );
    for (final (x, y, r, a) in _snow) {
      canvas.drawCircle(
        Offset(size.width * x, size.height * y),
        r,
        Paint()..color = Colors.white.withValues(alpha: a),
      );
    }
    for (final (x, y, r, a) in _stars) {
      canvas.drawPath(
        _sparkle(Offset(size.width * x, size.height * y), r),
        Paint()..color = _paleGold.withValues(alpha: a),
      );
    }

    const band = 14.0;
    final knot = Offset(size.width - 54, size.height - band / 2);
    paintSatinBand(
      canvas,
      Rect.fromLTWH(knot.dx - band / 2, 0, band, size.height),
      GiftRibbonSatin.gold,
    );
    final horizontal = Rect.fromLTWH(0, size.height - band, size.width, band);
    final shade = Rect.fromLTWH(0, size.height, size.width, 10);
    canvas.drawRect(
      shade,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0x2E5D2132), Color(0x005D2132)],
        ).createShader(shade),
    );
    paintSatinBand(canvas, horizontal, GiftRibbonSatin.gold);
    paintGiftBow(canvas, knot, 40, GiftRibbonSatin.gold);
  }

  @override
  bool shouldRepaint(_FestiveLidPainter oldDelegate) => false;
}

class _SprigDividerPainter extends CustomPainter {
  const _SprigDividerPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final mid = Offset(size.width / 2, size.height / 2);
    final rule = Paint()
      ..color = const Color(0xFFDCC08A)
      ..strokeWidth = 1;
    canvas.drawLine(Offset(0, mid.dy), Offset(mid.dx - 46, mid.dy), rule);
    canvas.drawLine(
      Offset(mid.dx + 46, mid.dy),
      Offset(size.width, mid.dy),
      rule,
    );

    final needle = Paint()
      ..strokeCap = StrokeCap.round
      ..strokeWidth = 1.5;
    for (final side in [-1.0, 1.0]) {
      for (var i = 1; i <= 9; i++) {
        final t = i / 9;
        final at = mid + Offset(side * (6 + 30 * t), 3 - 6 * t * t);
        final reach = 8.5 - 3.5 * t;
        needle.color = Color.lerp(
          const Color(0xFF2F5A43),
          const Color(0xFF5F8F6C),
          t,
        )!;
        canvas.drawLine(at, at + Offset(side * reach * 0.75, -reach), needle);
        canvas.drawLine(at, at + Offset(side * reach * 0.75, reach), needle);
      }
      canvas.drawLine(
        mid + Offset(side * 4, 3),
        mid + Offset(side * 38, -3),
        Paint()
          ..color = const Color(0xFF3B6A4E)
          ..strokeCap = StrokeCap.round
          ..strokeWidth = 1.6,
      );
    }
    for (final (dx, dy, r) in [
      (-4.5, 1.0, 4.2),
      (4.5, 1.5, 4.2),
      (0.0, -5.0, 4.0),
    ]) {
      final at = mid + Offset(dx, dy);
      canvas.drawCircle(at, r, Paint()..color = const Color(0xFFB02A3C));
      canvas.drawCircle(
        at + Offset(-r * 0.3, -r * 0.35),
        r * 0.28,
        Paint()..color = const Color(0xCCFFFFFF),
      );
    }
  }

  @override
  bool shouldRepaint(_SprigDividerPainter oldDelegate) => false;
}
