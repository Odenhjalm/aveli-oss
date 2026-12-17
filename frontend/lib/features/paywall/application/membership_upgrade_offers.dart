// ignore_for_file: depend_on_referenced_packages

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/paywall/application/storekit_membership_controller.dart';
import 'package:aveli/shared/utils/money.dart';
import 'package:in_app_purchase_storekit/in_app_purchase_storekit.dart';

class MembershipUpgradePrice {
  const MembershipUpgradePrice({
    required this.name,
    required this.price,
    this.checkoutInterval,
  });
  final String name;
  final String price;
  final String? checkoutInterval;
}

String _period(String unit, int count) {
  if (count == 1 && unit == 'month') return 'i månaden';
  if (count == 1 && unit == 'year') return 'om året';
  final label = switch (unit) {
    'day' => count == 1 ? 'dag' : 'dagar',
    'week' => count == 1 ? 'vecka' : 'veckor',
    'month' => count == 1 ? 'månad' : 'månader',
    'year' => 'år',
    _ => throw const FormatException('Ogiltig prisperiod'),
  };
  return '/ $count $label';
}

final membershipUpgradeOffersProvider =
    FutureProvider<List<MembershipUpgradePrice>>((ref) async {
      final config = ref.watch(appConfigProvider);
      if (config.isIosOrientedRuntime) {
        final state = ref.watch(storeKitMembershipControllerProvider);
        final offers = <MembershipUpgradePrice>[];
        for (final product in state.products.values) {
          String? period;
          if (product is AppStoreProductDetails) {
            final value = product.skProduct.subscriptionPeriod;
            if (value != null) {
              period = _period(value.unit.name, value.numberOfUnits);
            }
          } else if (product is AppStoreProduct2Details) {
            final value = product.sk2Product.subscription?.subscriptionPeriod;
            if (value != null) period = _period(value.unit.name, value.value);
          }
          if (period != null) {
            offers.add(
              MembershipUpgradePrice(
                name: product.title,
                price: '${product.price} $period',
                checkoutInterval: storeKitMembershipIntervalForProductId(
                  product.id,
                ),
              ),
            );
          }
        }
        if (offers.isEmpty) throw StateError('Prisuppgifter saknas');
        return offers;
      }
      final data = await ref
          .watch(apiClientProvider)
          .get<Map<String, dynamic>>('/api/billing/membership-offers');
      return (data['offers'] as List).map((raw) {
        final offer = Map<String, dynamic>.from(raw as Map);
        final minor = offer['amount_minor'] as int;
        final currency = (offer['currency'] as String).toUpperCase();
        final amount = currency == 'SEK'
            ? formatLearnerSekFromOre(minor)
            : '${(minor / 100).toStringAsFixed(2)} $currency';
        return MembershipUpgradePrice(
          name: offer['name'] as String,
          checkoutInterval: offer['checkout_interval'] as String,
          price:
              '$amount '
              '${_period(offer['interval'] as String, offer['interval_count'] as int)}',
        );
      }).toList();
    });
