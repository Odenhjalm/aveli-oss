@TestOn('browser')
library;

// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:html' as html;

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';
import 'package:aveli/shared/widgets/go_router_back_button.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

void main() {
  testWidgets('Back on an unknown web route uses its browser history entry', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: '/home',
      routes: [
        GoRoute(
          path: '/home',
          name: AppRoute.home,
          builder: (_, _) => const Text('Hem'),
        ),
      ],
      errorBuilder: (_, _) => const Scaffold(body: GoRouterBackButton()),
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(child: MaterialApp.router(routerConfig: router)),
    );
    await tester.pumpAndSettle();
    router.go('/missing', extra: webHistoryEntry);
    await tester.pumpAndSettle();
    expect(router.canPop(), isFalse);

    final original = html.window.location.href;
    addTearDown(() => html.window.history.replaceState(null, '', original));
    html.window.history.replaceState(null, '', '#/previous');
    html.window.history.pushState(null, '', '#/missing');
    final popped = html.window.onPopState.first;
    await tester.tap(find.byIcon(Icons.arrow_back_rounded));
    await tester.runAsync(() => popped.timeout(const Duration(seconds: 5)));
    expect(html.window.location.hash, '#/previous');
  });
}
