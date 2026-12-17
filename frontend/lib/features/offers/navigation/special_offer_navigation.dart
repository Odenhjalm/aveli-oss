import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher_string.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';

typedef SpecialOfferUrlLauncher =
    Future<bool> Function(String url, {LaunchMode mode});

class SpecialOfferAuthorityContext extends Equatable {
  const SpecialOfferAuthorityContext({
    required this.eligibilityId,
    required this.sourceAuthority,
    required this.courseGroupId,
    required this.premiumOfferFamilyBindingId,
    required this.specialOfferId,
  });

  factory SpecialOfferAuthorityContext.fromTarget(Map<String, dynamic> target) {
    final context = maybeFromTarget(target);
    if (context == null) {
      throw StateError('Invalid special offer authority target');
    }
    return context;
  }

  static bool hasPartialAuthorityTarget(Map<String, dynamic> target) {
    return _targetString(target, 'eligibility_id', 'eligibilityId') != null ||
        _targetString(target, 'source_authority', 'sourceAuthority') != null ||
        _targetString(target, 'course_group_id', 'courseGroupId') != null ||
        _targetString(
              target,
              'premium_offer_family_binding_id',
              'premiumOfferFamilyBindingId',
            ) !=
            null;
  }

  static SpecialOfferAuthorityContext? maybeFromTarget(
    Map<String, dynamic> target,
  ) {
    final eligibilityId = _targetString(
      target,
      'eligibility_id',
      'eligibilityId',
    );
    final sourceAuthority = _targetString(
      target,
      'source_authority',
      'sourceAuthority',
    );
    final courseGroupId = _targetString(
      target,
      'course_group_id',
      'courseGroupId',
    );
    final premiumOfferFamilyBindingId = _targetString(
      target,
      'premium_offer_family_binding_id',
      'premiumOfferFamilyBindingId',
    );
    final specialOfferId = _targetString(
      target,
      'special_offer_id',
      'specialOfferId',
    );
    if (eligibilityId == null ||
        sourceAuthority == null ||
        courseGroupId == null ||
        premiumOfferFamilyBindingId == null ||
        specialOfferId == null) {
      return null;
    }
    return SpecialOfferAuthorityContext(
      eligibilityId: eligibilityId,
      sourceAuthority: sourceAuthority,
      courseGroupId: courseGroupId,
      premiumOfferFamilyBindingId: premiumOfferFamilyBindingId,
      specialOfferId: specialOfferId,
    );
  }

  final String eligibilityId;
  final String sourceAuthority;
  final String courseGroupId;
  final String premiumOfferFamilyBindingId;
  final String specialOfferId;

  Map<String, String> toBackendPayload() {
    return {
      'eligibility_id': eligibilityId,
      'source_authority': sourceAuthority,
      'course_group_id': courseGroupId,
      'premium_offer_family_binding_id': premiumOfferFamilyBindingId,
      'special_offer_id': specialOfferId,
    };
  }

  @override
  List<Object?> get props => [
    eligibilityId,
    sourceAuthority,
    courseGroupId,
    premiumOfferFamilyBindingId,
    specialOfferId,
  ];
}

class SpecialOfferRouteArgs extends Equatable {
  const SpecialOfferRouteArgs({this.authorityContext});

  final SpecialOfferAuthorityContext? authorityContext;

  @override
  List<Object?> get props => [authorityContext];
}

void openSpecialOfferFromAuthorityContext(
  BuildContext context, {
  required SpecialOfferAuthorityContext authorityContext,
}) {
  context.pushNamed(
    AppRoute.specialOffer,
    pathParameters: {'id': authorityContext.specialOfferId},
    extra: SpecialOfferRouteArgs(authorityContext: authorityContext),
  );
}

void openSpecialOfferFromCard(
  BuildContext context, {
  required String specialOfferId,
}) {
  unawaited(
    openSpecialOfferFromCardAsync(context, specialOfferId: specialOfferId),
  );
}

@visibleForTesting
Future<void> openSpecialOfferFromCardAsync(
  BuildContext context, {
  required String specialOfferId,
  Uri? currentUri,
  SpecialOfferUrlLauncher launcher = launchUrlString,
}) async {
  final config = ProviderScope.containerOf(
    context,
    listen: false,
  ).read(appConfigProvider);
  final canonicalUri = canonicalSpecialOfferUri(
    specialOfferId: specialOfferId,
    frontendBaseUrl: config.frontendBaseUrl,
  );

  if (canonicalUri != null &&
      shouldOpenSpecialOfferOnCanonicalHost(
        currentUri: currentUri ?? Uri.base,
        canonicalUri: canonicalUri,
      )) {
    final launched = await launcher(
      canonicalUri.toString(),
      mode: LaunchMode.platformDefault,
    );
    if (launched) return;
  }

  if (!context.mounted) return;
  context.pushNamed(
    AppRoute.specialOffer,
    pathParameters: {'id': specialOfferId},
  );
}

@visibleForTesting
Uri? canonicalSpecialOfferUri({
  required String specialOfferId,
  required String frontendBaseUrl,
}) {
  final base = Uri.tryParse(frontendBaseUrl.trim());
  if (base == null || !base.hasScheme || !base.hasAuthority) return null;
  return Uri(
    scheme: base.scheme,
    userInfo: base.userInfo,
    host: base.host,
    port: base.hasPort ? base.port : null,
    path: RoutePath.specialOfferWithId(specialOfferId),
  );
}

@visibleForTesting
bool shouldOpenSpecialOfferOnCanonicalHost({
  required Uri currentUri,
  required Uri canonicalUri,
}) {
  final currentHost = currentUri.host.trim().toLowerCase();
  final canonicalHost = canonicalUri.host.trim().toLowerCase();
  if (currentHost.isEmpty || canonicalHost.isEmpty) return false;
  if (currentHost == canonicalHost) return false;
  return currentHost == 'studio.example.invalid' || currentHost == 'studio.example.invalid';
}

String? _targetString(
  Map<String, dynamic> target,
  String snakeKey,
  String camelKey,
) {
  final value = target[snakeKey] ?? target[camelKey];
  if (value is! String) return null;
  final normalized = value.trim();
  return normalized.isEmpty ? null : normalized;
}
