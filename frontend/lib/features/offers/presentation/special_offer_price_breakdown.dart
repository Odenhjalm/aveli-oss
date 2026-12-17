import 'package:flutter/material.dart';

import 'package:aveli/features/offers/data/special_offer_price_quote.dart';

class SpecialOfferPriceBreakdown extends StatelessWidget {
  const SpecialOfferPriceBreakdown({
    super.key,
    required this.quote,
    this.totalLabel = 'Att betala',
    this.priceKey,
  });

  final SpecialOfferPriceQuote quote;
  final String totalLabel;
  final Key? priceKey;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (quote.ownedCourseCount > 0 &&
            !quote.allCoursesOwned &&
            !quote.hasDeduction) ...[
          Text(
            'Du äger redan ${quote.ownedCourseCount} av kurserna. '
            'Vi kan inte verifiera något tidigare betalt belopp att dra av.',
          ),
          const SizedBox(height: 12),
        ],
        if (quote.hasDeduction || quote.smallBalanceCreditAmountCents > 0) ...[
          _PriceRow(label: 'Paketpris', amount: quote.formattedPackagePrice),
          const SizedBox(height: 4),
        ],
        if (quote.hasDeduction) ...[
          _PriceRow(
            label: 'Avdrag för tidigare kursköp',
            amount: '−${quote.formattedDeduction}',
          ),
          const SizedBox(height: 8),
        ],
        if (quote.ownedCourses.isNotEmpty) ...[
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            childrenPadding: const EdgeInsets.only(bottom: 12),
            expandedCrossAxisAlignment: CrossAxisAlignment.start,
            title: const Text('Visa kursavdrag'),
            children: [
              for (final course in quote.ownedCourses)
                _OwnedCourseCreditDetails(
                  key: ValueKey(
                    'special-offer-course-credit-${course.courseId}',
                  ),
                  course: course,
                ),
            ],
          ),
          const SizedBox(height: 8),
        ],
        if (quote.smallBalanceCreditAmountCents > 0) ...[
          _PriceRow(
            label: 'Litet restbelopp efterskänks',
            amount: '−${quote.formattedSmallBalanceCredit}',
          ),
          const SizedBox(height: 8),
        ],
        Row(
          children: [
            Expanded(
              child: Text(totalLabel, style: theme.textTheme.titleMedium),
            ),
            const SizedBox(width: 12),
            Text(
              quote.formattedPayablePrice,
              key: priceKey,
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _OwnedCourseCreditDetails extends StatelessWidget {
  const _OwnedCourseCreditDetails({super.key, required this.course});

  final SpecialOfferOwnedCourseCredit course;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(course.courseTitle, style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 4),
        _PriceRow(label: 'Tidigare betalt', amount: course.formattedPaidAmount),
        _PriceRow(label: 'Avdrag i paketet', amount: course.formattedDeduction),
        if (course.paidAmountCents == 0) ...[
          const SizedBox(height: 4),
          const Text(
            'Inget tidigare betalt belopp kunde verifieras för den här kursen.',
          ),
        ],
        if (course.allocationNote case final note?) ...[
          const SizedBox(height: 4),
          Text(note),
        ],
      ],
    ),
  );
}

class _PriceRow extends StatelessWidget {
  const _PriceRow({required this.label, required this.amount});
  final String label;
  final String amount;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Expanded(child: Text(label)),
      const SizedBox(width: 12),
      Text(amount),
    ],
  );
}
