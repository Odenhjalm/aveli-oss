import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';

class MembershipTierElectionOffers {
  const MembershipTierElectionOffers({
    required this.headline,
    required this.details,
  });

  final String headline;
  final List<String> details;

  factory MembershipTierElectionOffers.fromResponse(Map<String, dynamic> data) {
    final values = data['offers'];
    if (values is! List || values.isEmpty) {
      throw const FormatException('Prisuppgifter saknas');
    }
    final offers = values.map((value) {
      if (value is! Map) throw const FormatException('Ogiltigt medlemspris');
      return _Offer.fromJson(Map<String, dynamic>.from(value));
    }).toList();
    offers.sort((a, b) => a.order.compareTo(b.order));
    final monthly = offers.where(
      (offer) => offer.unit == 'month' && offer.count == 1,
    );
    final yearly = offers.where(
      (offer) => offer.unit == 'year' && offer.count == 1,
    );
    String? saving;
    if (monthly.length == 1 && yearly.length == 1) {
      final month = monthly.single;
      final year = yearly.single;
      final difference = month.amountMinor * 12 - year.amountMinor;
      if (month.currency == year.currency && difference > 0) {
        saving = 'Spara ${year.formatAmount(difference)} per år';
      }
    }
    return MembershipTierElectionOffers(
      headline: offers.first.label,
      details: [
        for (final offer in offers.skip(1)) offer.label,
        if (saving != null) saving,
      ],
    );
  }
}

class _Offer {
  const _Offer(this.amountMinor, this.currency, this.unit, this.count);

  factory _Offer.fromJson(Map<String, dynamic> json) {
    final amount = json['amount_minor'];
    final currency = json['currency'];
    final unit = json['interval'];
    final count = json['interval_count'];
    if (amount is! int ||
        amount <= 0 ||
        currency is! String ||
        !RegExp(r'^[a-zA-Z]{3}$').hasMatch(currency) ||
        unit is! String ||
        !const {'day', 'week', 'month', 'year'}.contains(unit) ||
        count is! int ||
        count < 1) {
      throw const FormatException('Ogiltigt medlemspris');
    }
    return _Offer(amount, currency.toUpperCase(), unit, count);
  }

  final int amountMinor;
  final String currency;
  final String unit;
  final int count;

  int get order => switch (unit) {
    'month' => 0,
    'year' => 1,
    'week' => 2,
    _ => 3,
  };

  String formatAmount(int minor) {
    final decimals = NumberFormat.currency(name: currency).decimalDigits ?? 2;
    final scale = math.pow(10, decimals).toInt();
    return NumberFormat.currency(
      locale: 'sv_SE',
      name: currency,
      symbol: currency == 'SEK' ? 'kr' : currency,
      decimalDigits: minor % scale == 0 ? 0 : decimals,
    ).format(minor / scale);
  }

  String get label {
    final period = switch (unit) {
      'day' => count == 1 ? 'dag' : '$count dagar',
      'week' => count == 1 ? 'vecka' : '$count veckor',
      'month' => count == 1 ? 'mån' : '$count månader',
      _ => count == 1 ? 'år' : '$count år',
    };
    return '${formatAmount(amountMinor)}/$period';
  }
}

final membershipTierElectionOffersProvider =
    FutureProvider<MembershipTierElectionOffers>((ref) async {
      final policy = ref.watch(learnerReleaseUiPolicyProvider);
      if (policy.hideSubscriptionEconomy) {
        throw StateError('Medlemspriser visas inte i den här appversionen.');
      }
      final config = ref.watch(appConfigProvider);
      if (config.isIosOrientedRuntime) {
        final native = await ref.watch(membershipUpgradeOffersProvider.future);
        if (native.isEmpty) throw StateError('Prisuppgifter saknas');
        return MembershipTierElectionOffers(
          headline: native.first.price,
          details: native.skip(1).map((offer) => offer.price).toList(),
        );
      }
      final data = await ref
          .watch(apiClientProvider)
          .get<Map<String, dynamic>>('/api/billing/membership-offers');
      return MembershipTierElectionOffers.fromResponse(data);
    });
