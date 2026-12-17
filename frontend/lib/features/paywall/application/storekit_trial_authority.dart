// ignore_for_file: depend_on_referenced_packages

import 'package:flutter/foundation.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:in_app_purchase/in_app_purchase.dart';
import 'package:in_app_purchase_storekit/in_app_purchase_storekit.dart'
    show AppStoreProduct2Details, AppStoreProductDetails;
import 'package:in_app_purchase_storekit/store_kit_2_wrappers.dart'
    show
        SK2ProductType,
        SK2SubscriptionOfferPaymentMode,
        SK2SubscriptionOfferType,
        SK2SubscriptionPeriodUnit;
import 'package:in_app_purchase_storekit/store_kit_wrappers.dart'
    show
        SKProductDiscountPaymentMode,
        SKProductDiscountType,
        SKSubscriptionPeriodUnit;

enum StoreKitOrdinaryOfferState {
  noIntroOffer,
  introOfferPresent,
  introOfferEligibilityUnknown,
  productMetadataUnknown,
}

@immutable
class StoreKitOrdinaryOfferAssessment {
  const StoreKitOrdinaryOfferAssessment(this.configuration);
  final StoreKitOrdinaryOfferState configuration;
  StoreKitOrdinaryOfferState? get eligibility =>
      configuration == StoreKitOrdinaryOfferState.introOfferPresent
      ? StoreKitOrdinaryOfferState.introOfferEligibilityUnknown : null;
  bool get permitsOrdinaryPurchase =>
      configuration == StoreKitOrdinaryOfferState.noIntroOffer;
}

bool isOrdinaryStoreKitSignup(EntryState? entry) {
  if (entry == null) return false;
  final membership = entry.membership;
  return entry.needsPayment && !entry.membershipActive &&
      !entry.needsTierElection && !entry.onboardingCompleted &&
      entry.onboardingState == EntryOnboardingState.incomplete &&
      entry.pendingInvitationCount == 0 && membership != null &&
      !membership.isActive && membership.lifecycleState == EntryMembershipLifecycleState.none &&
      membership.source == null && membership.status == null &&
      membership.provider == null && membership.providerCustomerId == null &&
      membership.providerSubscriptionId == null &&
      membership.canPurchase && !membership.canReactivate;
}

enum StoreKitTrialPeriodUnit { day, week, month, year }

@immutable
class StoreKitIntroductoryTrialOffer {
  const StoreKitIntroductoryTrialOffer({
    required this.unitCount,
    required this.unit,
  });

  final int unitCount;
  final StoreKitTrialPeriodUnit unit;

  String get durationText {
    return '$unitCount ${_unitLabel(unit, unitCount)}';
  }

  static String _unitLabel(StoreKitTrialPeriodUnit unit, int count) {
    switch (unit) {
      case StoreKitTrialPeriodUnit.day:
        return count == 1 ? 'dag' : 'dagar';
      case StoreKitTrialPeriodUnit.week:
        return count == 1 ? 'vecka' : 'veckor';
      case StoreKitTrialPeriodUnit.month:
        return count == 1 ? 'månad' : 'månader';
      case StoreKitTrialPeriodUnit.year:
        return 'år';
    }
  }
}

class StoreKitTrialAuthority {
  const StoreKitTrialAuthority();

  StoreKitOrdinaryOfferAssessment ordinaryOfferForProduct(ProductDetails? product) {
    const unknown = StoreKitOrdinaryOfferAssessment(StoreKitOrdinaryOfferState.productMetadataUnknown);
    const present = StoreKitOrdinaryOfferAssessment(StoreKitOrdinaryOfferState.introOfferPresent);
    const absent = StoreKitOrdinaryOfferAssessment(StoreKitOrdinaryOfferState.noIntroOffer);
    if (product is AppStoreProductDetails) {
      final native = product.skProduct;
      if (native.introductoryPrice != null || native.discounts.any(
          (offer) => offer.type == SKProductDiscountType.introductory)) {
        return present;
      }
      if (native.subscriptionGroupIdentifier?.isNotEmpty != true ||
          native.subscriptionPeriod == null || native.subscriptionPeriod!.numberOfUnits <= 0) {
        return unknown;
      }
      return absent;
    }
    if (product is AppStoreProduct2Details) {
      final subscription = product.sk2Product.subscription;
      if (subscription == null || product.sk2Product.type != SK2ProductType.autoRenewable) return unknown;
      if (subscription.promotionalOffers.any(
          (offer) => offer.type == SK2SubscriptionOfferType.introductory)) {
        return present;
      }
      if (subscription.subscriptionGroupID.isEmpty || subscription.subscriptionPeriod.value <= 0) return unknown;
      return absent;
    }
    return unknown;
  }

  StoreKitIntroductoryTrialOffer? offerForProduct(ProductDetails? product) {
    if (product is AppStoreProductDetails) {
      return _offerFromStoreKit1(product);
    }
    if (product is AppStoreProduct2Details) {
      return _offerFromStoreKit2(product);
    }
    return null;
  }

  StoreKitIntroductoryTrialOffer? _offerFromStoreKit1(
    AppStoreProductDetails product,
  ) {
    final introductoryPrice = product.skProduct.introductoryPrice;
    if (introductoryPrice == null) return null;
    if (introductoryPrice.type != SKProductDiscountType.introductory) {
      return null;
    }
    if (introductoryPrice.paymentMode !=
        SKProductDiscountPaymentMode.freeTrail) {
      return null;
    }
    final numberOfPeriods = introductoryPrice.numberOfPeriods;
    final periodUnits = introductoryPrice.subscriptionPeriod.numberOfUnits;
    if (numberOfPeriods <= 0 || periodUnits <= 0) return null;
    return StoreKitIntroductoryTrialOffer(
      unitCount: numberOfPeriods * periodUnits,
      unit: _unitFromStoreKit1(introductoryPrice.subscriptionPeriod.unit),
    );
  }

  StoreKitIntroductoryTrialOffer? _offerFromStoreKit2(
    AppStoreProduct2Details product,
  ) {
    final offers = product.sk2Product.subscription?.promotionalOffers;
    if (offers == null || offers.isEmpty) return null;
    for (final offer in offers) {
      if (offer.type != SK2SubscriptionOfferType.introductory) continue;
      if (offer.paymentMode != SK2SubscriptionOfferPaymentMode.freeTrial) {
        continue;
      }
      if (offer.periodCount <= 0 || offer.period.value <= 0) continue;
      return StoreKitIntroductoryTrialOffer(
        unitCount: offer.periodCount * offer.period.value,
        unit: _unitFromStoreKit2(offer.period.unit),
      );
    }
    return null;
  }

  StoreKitTrialPeriodUnit _unitFromStoreKit1(SKSubscriptionPeriodUnit unit) {
    switch (unit) {
      case SKSubscriptionPeriodUnit.day:
        return StoreKitTrialPeriodUnit.day;
      case SKSubscriptionPeriodUnit.week:
        return StoreKitTrialPeriodUnit.week;
      case SKSubscriptionPeriodUnit.month:
        return StoreKitTrialPeriodUnit.month;
      case SKSubscriptionPeriodUnit.year:
        return StoreKitTrialPeriodUnit.year;
    }
  }

  StoreKitTrialPeriodUnit _unitFromStoreKit2(SK2SubscriptionPeriodUnit unit) {
    switch (unit) {
      case SK2SubscriptionPeriodUnit.day:
        return StoreKitTrialPeriodUnit.day;
      case SK2SubscriptionPeriodUnit.week:
        return StoreKitTrialPeriodUnit.week;
      case SK2SubscriptionPeriodUnit.month:
        return StoreKitTrialPeriodUnit.month;
      case SK2SubscriptionPeriodUnit.year:
        return StoreKitTrialPeriodUnit.year;
    }
  }
}
