import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';

enum GiftProductKind {
  course('course'),
  specialOffer('special_offer');

  const GiftProductKind(this.wireName);
  final String wireName;

  static GiftProductKind? parse(String? value) {
    for (final kind in values) {
      if (kind.wireName == value) return kind;
    }
    return null;
  }
}

typedef GiftProduct = ({GiftProductKind kind, String productId});
typedef DecemberGiftPackage = ({
  String id,
  String title,
  int months,
  int trioCents,
});

typedef GiftIdentity = ({String? userId, int generation, bool hasToken});

final giftIdentityProvider = Provider<GiftIdentity>((ref) {
  final auth = ref.watch(authControllerProvider);
  return (
    userId: auth.sessionUserId ?? auth.profile?.id,
    generation: auth.sessionGeneration,
    hasToken: auth.hasStoredToken,
  );
});

bool isGiftIdentityAuthenticated(GiftIdentity identity) =>
    identity.hasToken && identity.userId != null;

class GiftQuote {
  const GiftQuote({
    required this.available,
    this.title,
    this.amountCents,
    this.currency,
    this.includedMembershipMonths = 0,
    this.termsHash,
    this.trioTermsHash,
    this.trioAmountCents,
  });

  final bool available;
  final String? title;
  final int? amountCents;
  final String? currency;
  final int includedMembershipMonths;
  final String? termsHash;
  final String? trioTermsHash;
  final int? trioAmountCents;

  factory GiftQuote.fromJson(Map<String, dynamic> data) {
    if (data['available'] == false) return const GiftQuote(available: false);
    if (data['available'] != true ||
        !_hasText(data['title']) ||
        !_positiveAmount(data['amount_cents']) ||
        data['currency'] != 'sek' ||
        data['validity_months'] != 12 ||
        data['included_membership_months'] is! int ||
        (data['included_membership_months'] as int) < 0 ||
        data['terms_hash'] is! String ||
        !RegExp(r'^[a-f0-9]{64}$').hasMatch(data['terms_hash'] as String)) {
      throw const FormatException('Presentkortets pris kunde inte verifieras.');
    }
    final trioHash = data['trio_terms_hash'];
    final trioAmount = data['trio_amount_cents'];
    if ((trioHash != null || trioAmount != null) &&
        (trioHash is! String ||
            !RegExp(r'^[a-f0-9]{64}$').hasMatch(trioHash) ||
            trioAmount != (data['amount_cents'] as int) * 2)) {
      throw const FormatException('Erbjudandets pris kunde inte verifieras.');
    }
    return GiftQuote(
      trioTermsHash: trioHash as String?,
      trioAmountCents: trioAmount as int?,
      available: true,
      title: data['title'] as String,
      amountCents: data['amount_cents'] as int,
      currency: data['currency'] as String,
      includedMembershipMonths: data['included_membership_months'] as int,
      termsHash: data['terms_hash'] as String,
    );
  }
}

enum GiftOrderStatus {
  pending,
  issued,
  redeemed,
  failed,
  refunded,
  review,
  expired,
}

class GiftCheckoutLaunch {
  const GiftCheckoutLaunch({required this.orderId, this.checkoutUrl});
  final String orderId;
  final String? checkoutUrl;

  factory GiftCheckoutLaunch.fromJson(Map<String, dynamic> data) {
    final orderId = data['order_id'];
    final url = data['checkout_url'];
    if (!isGiftRequestId(orderId) ||
        (url != null &&
            (url is! String ||
                !isVerifiedHostedCheckoutUrl(url) ||
                data['status'] != 'pending')) ||
        (url == null &&
            !GiftOrderStatus.values.any(
              (status) => status.name == data['status'],
            ))) {
      throw const FormatException(
        'Presentkortets kassa kunde inte verifieras.',
      );
    }
    return GiftCheckoutLaunch(
      orderId: orderId as String,
      checkoutUrl: url as String?,
    );
  }
}

class GiftDeliveryCard {
  const GiftDeliveryCard(this.number, this.status, this.code, this.emailState);
  final int number;
  final GiftOrderStatus status;
  final String? code;
  final String? emailState;

  factory GiftDeliveryCard.fromJson(Map<String, dynamic> data) {
    final status = GiftOrderStatus.values.byName(data['status'] as String);
    final code = data['code'] as String?;
    if (data['number'] is! int ||
        (status == GiftOrderStatus.issued) != _hasText(code)) {
      throw const FormatException('Presentkortet kunde inte verifieras.');
    }
    return GiftDeliveryCard(
      data['number'] as int,
      status,
      code,
      data['email_state'] as String?,
    );
  }
}

class GiftOrder {
  const GiftOrder({
    required this.status,
    required this.title,
    required this.amountCents,
    required this.currency,
    this.cards = const [],
    this.buyerEmailState,
    this.code,
    this.expiresAt,
  });
  final GiftOrderStatus status;
  final String title;
  final int amountCents;
  final String currency;
  final String? code;
  final DateTime? expiresAt;
  final List<GiftDeliveryCard> cards;
  final String? buyerEmailState;

  factory GiftOrder.fromJson(
    Map<String, dynamic> data, {
    String? expectedOrderId,
  }) {
    final status = GiftOrderStatus.values.where(
      (value) => value.name == data['status'],
    );
    if ((expectedOrderId != null && data['order_id'] != expectedOrderId) ||
        status.length != 1 ||
        !_hasText(data['title']) ||
        !_positiveAmount(data['amount_cents']) ||
        data['currency'] != 'sek' ||
        (data['code'] != null &&
            (status.single != GiftOrderStatus.issued ||
                !_hasText(data['code']))) ||
        (status.single == GiftOrderStatus.issued &&
            (!_hasText(data['code']) || data['expires_at'] == null)) ||
        (data['expires_at'] != null &&
            (data['expires_at'] is! String ||
                DateTime.tryParse(data['expires_at'] as String) == null))) {
      throw const FormatException(
        'Presentkortets status kunde inte verifieras.',
      );
    }
    return GiftOrder(
      cards: [
        for (final item in data['cards'] as List? ?? [])
          GiftDeliveryCard.fromJson(item as Map<String, dynamic>),
      ],
      buyerEmailState: data['buyer_email_state'] as String?,
      status: status.single,
      title: data['title'] as String,
      amountCents: data['amount_cents'] as int,
      currency: data['currency'] as String,
      code: data['code'] as String?,
      expiresAt: data['expires_at'] == null
          ? null
          : DateTime.parse(data['expires_at'] as String),
    );
  }
}

class GiftOrderSummary {
  const GiftOrderSummary({
    required this.orderId,
    required this.title,
    required this.status,
  });
  final String orderId;
  final String title;
  final GiftOrderStatus status;

  factory GiftOrderSummary.fromJson(Map<String, dynamic> data) {
    final statuses = GiftOrderStatus.values.where(
      (status) => status.name == data['status'],
    );
    if (!isGiftRequestId(data['order_id']) ||
        !_hasText(data['title']) ||
        statuses.length != 1) {
      throw const FormatException('Presentkorten kunde inte hämtas.');
    }
    return GiftOrderSummary(
      orderId: data['order_id'] as String,
      title: data['title'] as String,
      status: statuses.single,
    );
  }
}

class GiftRedemption {
  const GiftRedemption({
    required this.title,
    this.courseSlug,
    this.kind,
    this.includedMembershipMonths = 0,
  });
  final String title;
  final String? courseSlug;
  final GiftProductKind? kind;
  final int includedMembershipMonths;

  bool get isPackage =>
      kind == GiftProductKind.specialOffer ||
      (kind == null && courseSlug == null);

  factory GiftRedemption.fromJson(Map<String, dynamic> data) {
    final slug = data['course_slug'];
    final months = data['included_membership_months'] ?? 0;
    final wireKind = data['kind'];
    final kind = wireKind is String ? GiftProductKind.parse(wireKind) : null;
    if (data['status'] != 'redeemed' ||
        !_hasText(data['title']) ||
        (slug != null && !_hasText(slug)) ||
        (wireKind != null && kind == null) ||
        months is! int ||
        months < 0) {
      throw const FormatException('Inlösningen kunde inte verifieras.');
    }
    return GiftRedemption(
      title: data['title'] as String,
      courseSlug: slug as String?,
      kind: kind,
      includedMembershipMonths: months,
    );
  }
}

bool _hasText(Object? value) => value is String && value.trim().isNotEmpty;
bool _positiveAmount(Object? value) => value is int && value > 0;
bool isGiftRequestId(Object? value) =>
    value is String &&
    RegExp(
      r'^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$',
    ).hasMatch(value);

class GiftCardApi {
  GiftCardApi(this._client, {this.purchasesEnabled = true});
  final ApiClient _client;
  final bool purchasesEnabled;

  Future<bool> adventCampaign() => _read(
    () async =>
        (await _client.get<Map<String, dynamic>>(
          '/api/gift-cards/campaign',
          skipAuth: true,
        ))['active'] ==
        true,
  );

  Future<List<DecemberGiftPackage>> decemberPackages() => _read(() async {
    final data = await _client.get<Map<String, dynamic>>(
      '/api/gift-cards/packages',
      skipAuth: true,
    );
    return [
      for (final row in data['packages'] as List)
        (
          id: row['id'] as String,
          title: row['title'] as String,
          months: row['included_membership_months'] as int,
          trioCents: row['trio_amount_cents'] as int,
        ),
    ];
  });

  Future<String> sendCard(
    String orderId,
    int number,
    String address,
  ) => _read(() async {
    final data = await _client.post<Map<String, dynamic>>(
      '/api/gift-cards/orders/${Uri.encodeComponent(orderId)}/cards/$number/email',
      body: {'address': address.trim()},
    );
    return data['state'] as String;
  });

  Future<GiftQuote> availability(GiftProduct product) => _read(
    () async => GiftQuote.fromJson(
      await _client.get<Map<String, dynamic>>(
        '/api/gift-cards/availability',
        queryParameters: {
          'kind': product.kind.wireName,
          'product_id': product.productId,
        },
        skipAuth: true,
      ),
    ),
  );

  Future<GiftCheckoutLaunch> checkout({
    required GiftProduct product,
    required String termsHash,
    required String requestId,
  }) async {
    if (!purchasesEnabled) {
      throw ConfigurationFailure(
        message: 'Presentkort kan inte köpas i den här appversionen.',
      );
    }
    if (!isGiftRequestId(requestId)) {
      throw ValidationFailure(
        message: 'Öppna presentkortet igen för att fortsätta.',
      );
    }
    return _read(
      () async => GiftCheckoutLaunch.fromJson(
        await _client.post<Map<String, dynamic>>(
          '/api/gift-cards/checkout',
          body: {
            'kind': product.kind.wireName,
            'product_id': product.productId,
            'terms_hash': termsHash,
            'request_id': requestId,
          },
        ),
      ),
    );
  }

  Future<GiftOrder> order(String orderId) => _read(() async {
    if (!isGiftRequestId(orderId)) {
      throw ValidationFailure(
        message: 'Presentkortets köpreferens är ogiltig.',
      );
    }
    return GiftOrder.fromJson(
      await _client.get<Map<String, dynamic>>(
        '/api/gift-cards/orders/${Uri.encodeComponent(orderId)}',
      ),
      expectedOrderId: orderId,
    );
  });

  Future<List<GiftOrderSummary>> orders({String? before}) => _read(() async {
    final data = await _client.get<Map<String, dynamic>>(
      '/api/gift-cards/orders',
      queryParameters: {if (before != null) 'before': before},
    );
    final rows = data['orders'];
    if (rows is! List) {
      throw const FormatException('Presentkorten kunde inte hämtas.');
    }
    return rows
        .map(
          (row) =>
              GiftOrderSummary.fromJson(Map<String, dynamic>.from(row as Map)),
        )
        .toList(growable: false);
  });

  Future<GiftRedemption> redeem(String code) => _read(
    () async => GiftRedemption.fromJson(
      await _client.post<Map<String, dynamic>>(
        '/api/gift-cards/redeem',
        body: {'code': code.trim()},
      ),
    ),
  );

  Future<T> _read<T>(Future<T> Function() action) async {
    try {
      return await action();
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}

final decemberGiftPackagesProvider =
    FutureProvider.autoDispose<List<DecemberGiftPackage>>(
      (ref) => ref.watch(giftCardApiProvider).decemberPackages(),
    );

final giftCardApiProvider = Provider<GiftCardApi>(
  (ref) => GiftCardApi(
    ref.watch(apiClientProvider),
    purchasesEnabled: ref
        .watch(appConfigProvider)
        .stripePurchaseInitiationEnabled,
  ),
);

final giftQuoteProvider = FutureProvider.autoDispose
    .family<GiftQuote, GiftProduct>((ref, product) {
      final timer = Timer(const Duration(seconds: 30), ref.invalidateSelf);
      ref.onDispose(timer.cancel);
      return ref.watch(giftCardApiProvider).availability(product);
    });
