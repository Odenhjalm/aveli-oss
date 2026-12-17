import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/onboarding/data/profile_notice.dart';
import 'package:aveli/features/onboarding/presentation/profile_notice_view.dart';
import 'package:aveli/shared/theme/light_theme.dart';

const _notice = ProfileNotice(
  textVersion: 'synthetic-version',
  title: 'Backend title',
  body: 'Backend information',
);

Widget _app(AsyncValue<ProfileNotice> notice, VoidCallback onRetry) =>
    MaterialApp(
      theme: buildLightTheme(),
      home: Scaffold(
        backgroundColor: Colors.black,
        body: ProfileNoticeView(notice: notice, onRetry: onRetry),
      ),
    );

void main() {
  testWidgets('profile information stays black on its own opaque surface', (
    tester,
  ) async {
    await tester.pumpWidget(_app(const AsyncData(_notice), () {}));
    for (final message in [_notice.title, _notice.body]) {
      final finder = find.text(message);
      final text = tester.widget<Text>(finder);
      final context = tester.element(finder);
      final surface = context.findAncestorWidgetOfExactType<Material>()!;
      final color =
          text.style?.color ?? DefaultTextStyle.of(context).style.color!;
      expect(surface.color, Colors.white);
      expect(color, Colors.black);
      expect(
        (surface.color!.computeLuminance() + 0.05) /
            (color.computeLuminance() + 0.05),
        greaterThanOrEqualTo(4.5),
      );
    }
  });

  testWidgets(
    'profile information retry has an opaque surface and still retries',
    (tester) async {
      var retries = 0;
      await tester.pumpWidget(
        _app(
          AsyncError(StateError('transport'), StackTrace.empty),
          () => retries++,
        ),
      );
      final retry = find.byType(IconButton);
      final context = tester.element(retry);
      final surface = context.findAncestorWidgetOfExactType<Material>()!;
      expect(surface.color, Colors.white);
      expect(find.text(_notice.title), findsNothing);
      await tester.tap(retry);
      expect(retries, 1);
    },
  );
}
