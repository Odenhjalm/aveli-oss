import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_pages.dart';
import 'package:aveli/features/gift_cards/presentation/gift_redeem_section.dart';

import '../../helpers/app_shell_test_overrides.dart';

const _identity = (userId: 'recipient-a', generation: 1, hasToken: true);

class _Api extends GiftCardApi {
  _Api(this.result)
    : super(
        ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: const PublicContentTokenStorage(),
        ),
      );
  final Object result;
  final codes = <String>[];

  @override
  Future<GiftRedemption> redeem(String code) async {
    codes.add(code);
    final value = result;
    if (value is GiftRedemption) return value;
    throw value;
  }
}

Future<void> _pump(WidgetTester tester, _Api api) async {
  tester.view.physicalSize = const Size(900, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final router = GoRouter(
    initialLocation: '/profile',
    routes: [
      GoRoute(
        path: '/profile',
        builder: (_, _) => const Scaffold(
          body: Padding(
            padding: EdgeInsets.all(24),
            child: GiftRedeemSection(),
          ),
        ),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        giftCardApiProvider.overrideWithValue(api),
        giftIdentityProvider.overrideWithValue(_identity),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
}

void main() {
  test('message names the course that was just redeemed', () {
    expect(
      giftRedemptionMessage(
        const GiftRedemption(
          title: 'Meditation',
          courseSlug: 'meditation',
          kind: GiftProductKind.course,
        ),
      ),
      'Du har precis löst in presentkortet med kursen ”Meditation”. '
      'Kursen finns nu på ditt konto.',
    );
  });

  test('message names the package and its membership months', () {
    expect(
      giftRedemptionMessage(
        const GiftRedemption(
          title: 'Intuition',
          kind: GiftProductKind.specialOffer,
          includedMembershipMonths: 12,
        ),
      ),
      'Du har precis löst in presentkortet med paketet ”Intuition”. '
      'Paketets kurser och 12 månaders medlemskap finns nu på ditt konto.',
    );
  });

  test('receipt parses kind and months and refuses an unknown kind', () {
    final receipt = GiftRedemption.fromJson({
      'status': 'redeemed',
      'title': 'Intuition',
      'course_slug': null,
      'kind': 'special_offer',
      'included_membership_months': 9,
    });
    expect(receipt.isPackage, isTrue);
    expect(receipt.includedMembershipMonths, 9);
    expect(
      () => GiftRedemption.fromJson({
        'status': 'redeemed',
        'title': 'X',
        'kind': 'bundle',
      }),
      throwsFormatException,
    );
  });

  testWidgets('profile redeems the code and confirms the course', (
    tester,
  ) async {
    final api = _Api(
      const GiftRedemption(
        title: 'Meditation',
        courseSlug: 'meditation',
        kind: GiftProductKind.course,
      ),
    );
    await _pump(tester, api);
    await tester.tap(find.byKey(const ValueKey('profile-gift-redeem')));
    await tester.pump();
    expect(find.text('Ange koden från ditt presentkort.'), findsOneWidget);
    expect(api.codes, isEmpty);

    await tester.enterText(
      find.byKey(const ValueKey('profile-gift-code')),
      'ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567',
    );
    await tester.tap(find.byKey(const ValueKey('profile-gift-redeem')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(api.codes, ['ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567']);
    expect(find.text('Presentkortet är inlöst'), findsOneWidget);
    expect(
      find.text(
        'Du har precis löst in presentkortet med kursen ”Meditation”. '
        'Kursen finns nu på ditt konto.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('profile-gift-code')), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a refused code keeps the form and shows the backend message', (
    tester,
  ) async {
    final api = _Api(
      ServerFailure(
        message: 'Presentkortet har redan lösts in av ett annat konto.',
      ),
    );
    await _pump(tester, api);
    await tester.enterText(
      find.byKey(const ValueKey('profile-gift-code')),
      'ABCD',
    );
    await tester.tap(find.byKey(const ValueKey('profile-gift-redeem')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(
      find.text('Presentkortet har redan lösts in av ett annat konto.'),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('profile-gift-code')), findsOneWidget);
    expect(find.textContaining('Du har precis löst in'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
