@TestOn('browser')
library;

// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:html' as html;

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/routing/hash_url_hygiene.dart';

void main() {
  late final String originalLocation;

  setUpAll(() {
    originalLocation = html.window.location.href;
  });

  tearDown(() {
    html.window.history.replaceState(
      null,
      html.document.title,
      originalLocation,
    );
  });

  test('legacy path reset URL rewrites to canonical hash reset route', () {
    html.window.history.replaceState(
      null,
      html.document.title,
      '/reset-password?token=legacy-token%2Bencoded',
    );

    final routeLocation = normalizeLegacyPasswordResetPathUrl();

    expect(routeLocation, '/reset-password?token=legacy-token%2Bencoded');
    expect(html.window.location.pathname, '/');
    expect(html.window.location.search, isEmpty);
    expect(
      html.window.location.hash,
      '#/reset-password?token=legacy-token%2Bencoded',
    );
  });

  test('existing hash reset URL is not rewritten', () {
    html.window.history.replaceState(
      null,
      html.document.title,
      '/#/reset-password?token=hash-token',
    );

    final routeLocation = normalizeLegacyPasswordResetPathUrl();

    expect(routeLocation, isNull);
    expect(html.window.location.pathname, '/');
    expect(html.window.location.hash, '#/reset-password?token=hash-token');
  });

  test('public offer path URL rewrites to canonical hash offer route', () {
    html.window.history.replaceState(
      null,
      html.document.title,
      '/offers/offer-1?offer_link=opaque',
    );

    final routeLocation = normalizePublicAcquisitionOfferPathUrl();

    expect(routeLocation, '/offers/offer-1?offer_link=opaque');
    expect(html.window.location.pathname, '/');
    expect(html.window.location.search, isEmpty);
    expect(html.window.location.hash, '#/offers/offer-1?offer_link=opaque');
  });

  test(
    'an offer decoration is discarded and an authentication fragment survives',
    () {
      for (final fragment in [
        '#_=_',
        '#hem',
        '#/login',
        '#access_token=fixture',
      ]) {
        html.window.history.replaceState(
          null,
          '',
          '/offers/one?offer_link=test$fragment',
        );
        final normalized = normalizePublicAcquisitionOfferPathUrl();
        if (fragment == '#_=_' || fragment == '#hem') {
          expect(normalized, '/offers/one?offer_link=test');
        } else {
          expect(normalized, isNull);
          expect(html.window.location.hash, fragment);
        }
      }
    },
  );

  test('existing hash offer URL is not rewritten', () {
    html.window.history.replaceState(
      null,
      html.document.title,
      '/#/offers/offer-1?offer_link=opaque',
    );

    final routeLocation = normalizePublicAcquisitionOfferPathUrl();

    expect(routeLocation, isNull);
    expect(html.window.location.pathname, '/');
    expect(html.window.location.hash, '#/offers/offer-1?offer_link=opaque');
  });

  test('unrelated routes are not rewritten', () {
    html.window.history.replaceState(
      null,
      html.document.title,
      '/login?redirect=%2Fhome',
    );

    final routeLocation = normalizeLegacyPasswordResetPathUrl();

    expect(routeLocation, isNull);
    expect(html.window.location.pathname, '/login');
    expect(html.window.location.search, '?redirect=%2Fhome');
    expect(html.window.location.hash, isEmpty);
  });

  test('public offer normalizer leaves unrelated paths untouched', () {
    html.window.history.replaceState(
      null,
      html.document.title,
      '/login?redirect=%2Fhome',
    );

    final routeLocation = normalizePublicAcquisitionOfferPathUrl();

    expect(routeLocation, isNull);
    expect(html.window.location.pathname, '/login');
    expect(html.window.location.search, '?redirect=%2Fhome');
    expect(html.window.location.hash, isEmpty);
  });
}
