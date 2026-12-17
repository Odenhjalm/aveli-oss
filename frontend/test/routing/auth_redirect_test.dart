import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('only a local course overview may resume through account entry', () {
    expect(
      publicCourseOverview(Uri.parse('/course/svensk-kurs?source=email')),
      '/course/svensk-kurs',
    );
    for (final target in [
      'https://example.test/course/kurs',
      '//example.test/course/kurs',
      '/course/',
      '/course/a%2Fb',
      '/course/a%5Cb',
      '/course/%00',
      '/lesson/lesson-1',
      '/course/kurs/lesson',
      '/checkout/web',
    ]) {
      expect(publicCourseOverview(Uri.parse(target)), isNull, reason: target);
    }
  });

  const path = RoutePath.checkoutSpecialOfferAcquisition;
  final purchase = Uri(
    path: path,
    queryParameters: {
      'special_offer_id': 'offer',
      'acquisition_intent_id': 'intent',
      'acquisition_intent_token': 'opaque-intent-token',
      'expected_quote_id': 'quote',
      'eligibility_id': 'eligibility',
      'source_authority': 'intro_transition_milestone',
      'course_group_id': 'family',
      'premium_offer_family_binding_id': 'binding',
    },
  );

  test('ambiguous receipt identities are refused before and after login', () {
    const base = '/checkout/return';
    for (final query in [
      'purchase_order_id=A&purchase_order_id=B',
      'purchase_order_id=A&order_id=B',
      'special_offer_order_id=A&order_id=B',
      'special_offer_order_id=A&purchase_order_id=A',
      'purchase_order_id=A&session_id=first&session_id=second',
    ]) {
      final target = Uri.parse('$base?$query');
      expect(hasConsistentReceiptReferences(target), isFalse);
      expect(authRedirectParameters(target.toString()), isEmpty);
      expect(
        readAuthRedirect(Uri.parse('/login?redirect=$base&$query')),
        isNull,
      );
    }
    expect(
      readAuthRedirect(
        Uri.parse('/login?redirect=$base?order_id=A&purchase_order_id=B'),
      ),
      isNull,
    );
    final same = Uri.parse(
      '$base?order_id=A&purchase_order_id=A&purchase_order_id=A',
    );
    expect(hasConsistentReceiptReferences(same), isTrue);
    final restored = Uri.parse(
      readAuthRedirect(
        Uri(
          path: '/login',
          queryParameters: authRedirectParameters(same.toString()),
        ),
      )!,
    );
    expect(restored.queryParameters, {
      'order_id': 'A',
      'purchase_order_id': 'A',
    });
  });
  test(
    'receipt references survive login and hash reload without borrowing another order',
    () {
      const destination =
          '/checkout/return?purchase_order_id=A&session_id=cs_A';
      final entry = Uri(
        path: '/login',
        queryParameters: authRedirectParameters(destination),
      );
      final restored = Uri.parse(
        readAuthRedirect(Uri.parse(entry.toString()))!,
      );
      expect(restored.path, '/checkout/return');
      expect(restored.queryParameters, {
        'purchase_order_id': 'A',
        'session_id': 'cs_A',
      });
      expect(
        readAuthRedirect(
          Uri.parse(
            '/login?redirect=/checkout/return?purchase_order_id=A&purchase_order_id=B',
          ),
        ),
        isNull,
      );
    },
  );
  test(
    'reload and signup/login switches keep the same checkout and authority',
    () {
      String? target = purchase.toString();
      for (final page in ['/signup', '/login', '/signup']) {
        final printed = Uri(
          path: page,
          queryParameters: authRedirectParameters(target),
        );
        final restored = Uri.parse(printed.toString());
        expect(restored.queryParameters['redirect'], path);
        target = readAuthRedirect(restored);
        expect(Uri.parse(target!).queryParameters, purchase.queryParameters);
      }
    },
  );

  test('accepts existing nested and browser-split purchase continuations', () {
    final nested = Uri(
      path: '/signup',
      queryParameters: {'redirect': purchase.toString()},
    );
    expect(
      Uri.parse(readAuthRedirect(nested)!).queryParameters,
      purchase.queryParameters,
    );
    final split = Uri.parse(
      '/signup?redirect=$path?special_offer_id=offer'
      '&acquisition_intent_id=intent&acquisition_intent_token=opaque&expected_quote_id=seen',
    );
    final target = Uri.parse(readAuthRedirect(split)!);
    expect(target.path, path);
    expect(target.queryParameters['acquisition_intent_token'], 'opaque');
    expect(target.queryParameters['expected_quote_id'], 'seen');
  });

  test('does not mix two intents or forward the token to a different path', () {
    final mixed = Uri(
      path: '/login',
      queryParameters: {
        'redirect': purchase.toString(),
        'acquisition_intent_id': 'not-this-intent',
      },
    );
    expect(readAuthRedirect(mixed), isNull);
    for (final other in ['//other.test/', '/home', '/checkout/membership']) {
      final entry = Uri(
        path: '/login',
        queryParameters: {
          'redirect': other,
          'acquisition_intent_token': 'opaque',
        },
      );
      expect(readAuthRedirect(entry), other.startsWith('//') ? null : other);
    }
    expect(
      readAuthRedirect(
        Uri.parse('/signup?redirect=$path&special_offer_id=offer'),
      ),
      isNull,
    );
  });
}
