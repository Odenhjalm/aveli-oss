import 'package:flutter/foundation.dart';

@immutable
class SpecialOfferPriceQuote {
  const SpecialOfferPriceQuote({
    required this.quoteId,
    required this.currency,
    required this.packageAmountCents,
    required this.deductionAmountCents,
    required this.payableAmountCents,
    required this.ownedCourseCount,
    required this.includedMembershipDays,
    required this.formattedPackagePrice,
    required this.formattedDeduction,
    required this.formattedPayablePrice,
    required this.allCoursesOwned,
    this.smallBalanceCreditAmountCents = 0,
    this.formattedSmallBalanceCredit = '0 kr',
    this.ownedCourses = const [],
    this.educationDurationMonths,
  });

  final String quoteId;
  final String currency;
  final int packageAmountCents;
  final int deductionAmountCents;
  final int payableAmountCents;
  final int ownedCourseCount;
  final int? includedMembershipDays;
  final int? educationDurationMonths;
  final String formattedPackagePrice;
  final String formattedDeduction;
  final String formattedPayablePrice;
  final bool allCoursesOwned;
  final int smallBalanceCreditAmountCents;
  final String formattedSmallBalanceCredit;
  final List<SpecialOfferOwnedCourseCredit> ownedCourses;

  bool get hasDeduction => deductionAmountCents > 0;

  factory SpecialOfferPriceQuote.fromResponse(Object? payload) {
    if (payload is! Map) {
      throw const FormatException('Paketpriset kunde inte verifieras.');
    }
    String text(String field) {
      final value = payload[field];
      if (value is! String || value.trim().isEmpty) {
        throw FormatException('Invalid special offer price field: $field');
      }
      return value.trim();
    }

    int amount(String field) {
      final value = payload[field];
      if (value is! int || value < 0) {
        throw FormatException('Invalid special offer price field: $field');
      }
      return value;
    }

    final allCoursesOwned = payload['all_courses_owned'];
    if (allCoursesOwned is! bool) {
      throw const FormatException('Invalid special offer ownership field.');
    }
    final smallBalanceCredit =
        payload['small_balance_credit_amount_cents'] == null
        ? 0
        : amount('small_balance_credit_amount_cents');
    final ownedCourses = payload['owned_courses'];
    if (ownedCourses != null && ownedCourses is! List) {
      throw const FormatException('Invalid special offer course credits.');
    }
    final version = payload['terms_version'];
    final months = payload['education_duration_months'];
    if (version != null &&
        (version != 'education_package_v3' ||
            months is! int ||
            !{9, 12}.contains(months) ||
            payload['included_membership_months'] != months ||
            payload['included_membership_days'] != null ||
            payload['calendar_policy'] != 'utc_clamp_v1' ||
            payload['membership_extension_policy'] !=
                'append_paid_coverage_v1' ||
            payload['course_access_policy'] != 'retained_purchase_access_v1')) {
      throw const FormatException(
        'Utbildningsvillkoren kunde inte verifieras.',
      );
    }
    if (version == null &&
        (months != null || payload['included_membership_months'] != null)) {
      throw const FormatException('Utbildningsvillkoren saknar version.');
    }
    return SpecialOfferPriceQuote(
      quoteId: text('quote_id'),
      currency: text('currency'),
      packageAmountCents: amount('package_amount_cents'),
      deductionAmountCents: amount('deduction_amount_cents'),
      payableAmountCents: amount('payable_amount_cents'),
      ownedCourseCount: amount('owned_course_count'),
      includedMembershipDays: version == null
          ? amount('included_membership_days')
          : null,
      educationDurationMonths: version == null ? null : months as int,
      formattedPackagePrice: text('formatted_package_price'),
      formattedDeduction: text('formatted_deduction'),
      formattedPayablePrice: text('formatted_payable_price'),
      allCoursesOwned: allCoursesOwned,
      smallBalanceCreditAmountCents: smallBalanceCredit,
      formattedSmallBalanceCredit:
          smallBalanceCredit == 0 &&
              payload['formatted_small_balance_credit'] == null
          ? '0 kr'
          : text('formatted_small_balance_credit'),
      ownedCourses: ownedCourses == null
          ? const []
          : List.unmodifiable(
              (ownedCourses as List).map(
                SpecialOfferOwnedCourseCredit.fromResponse,
              ),
            ),
    );
  }
}

@immutable
class SpecialOfferOwnedCourseCredit {
  const SpecialOfferOwnedCourseCredit({
    required this.courseId,
    required this.courseTitle,
    required this.paidAmountCents,
    required this.deductionAmountCents,
    required this.formattedPaidAmount,
    required this.formattedDeduction,
    this.allocationNote,
  });

  final String courseId;
  final String courseTitle;
  final int paidAmountCents;
  final int deductionAmountCents;
  final String formattedPaidAmount;
  final String formattedDeduction;
  final String? allocationNote;

  factory SpecialOfferOwnedCourseCredit.fromResponse(Object? payload) {
    if (payload is! Map) {
      throw const FormatException('Invalid special offer course credit.');
    }
    String text(String field) {
      final value = payload[field];
      if (value is! String || value.trim().isEmpty) {
        throw FormatException('Invalid special offer course credit: $field');
      }
      return value.trim();
    }

    int amount(String field) {
      final value = payload[field];
      if (value is! int || value < 0) {
        throw FormatException('Invalid special offer course credit: $field');
      }
      return value;
    }

    return SpecialOfferOwnedCourseCredit(
      courseId: text('course_id'),
      courseTitle: text('course_title'),
      paidAmountCents: amount('paid_amount_cents'),
      deductionAmountCents: amount('deduction_amount_cents'),
      formattedPaidAmount: text('formatted_paid_amount'),
      formattedDeduction: text('formatted_deduction'),
      allocationNote: payload['allocation_note'] == null
          ? null
          : text('allocation_note'),
    );
  }
}
