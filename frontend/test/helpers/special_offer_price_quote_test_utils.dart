import 'package:aveli/features/offers/data/special_offer_price_quote.dart';

Map<String, Object?> specialOfferPriceQuotePayload({
  String quoteId = 'quote-1',
  bool allCoursesOwned = false,
  int includedMembershipDays = 0,
  List<Map<String, Object?>> ownedCourses = const [],
}) => {
  'quote_id': quoteId,
  'currency': 'sek',
  'package_amount_cents': 399000,
  'deduction_amount_cents': allCoursesOwned ? 399000 : 99000,
  'payable_amount_cents': allCoursesOwned ? 0 : 300000,
  'owned_course_count': allCoursesOwned ? 3 : 1,
  'included_membership_days': includedMembershipDays,
  'formatted_package_price': '3 990 kr',
  'formatted_deduction': allCoursesOwned ? '3 990 kr' : '990 kr',
  'formatted_payable_price': allCoursesOwned ? '0 kr' : '3 000 kr',
  'all_courses_owned': allCoursesOwned,
  'small_balance_credit_amount_cents': 0,
  'formatted_small_balance_credit': '0 kr',
  'owned_courses': ownedCourses,
};

Map<String, Object?> specialOfferOwnedCourseCreditPayload({
  String courseId = 'owned-course-1',
  String courseTitle = 'Medial utveckling',
  int paidAmountCents = 149000,
  int deductionAmountCents = 99000,
  String formattedPaidAmount = '1 490 kr',
  String formattedDeduction = '990 kr',
  String? allocationNote,
}) => {
  'course_id': courseId,
  'course_title': courseTitle,
  'paid_amount_cents': paidAmountCents,
  'deduction_amount_cents': deductionAmountCents,
  'formatted_paid_amount': formattedPaidAmount,
  'formatted_deduction': formattedDeduction,
  'allocation_note': allocationNote,
};

SpecialOfferPriceQuote specialOfferPriceQuote({
  String quoteId = 'quote-1',
  bool allCoursesOwned = false,
}) => SpecialOfferPriceQuote.fromResponse(
  specialOfferPriceQuotePayload(
    quoteId: quoteId,
    allCoursesOwned: allCoursesOwned,
  ),
);
