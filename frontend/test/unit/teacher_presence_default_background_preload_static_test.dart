import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test(
    'keeps the classroom background on demand and preserves boot connection hints',
    () {
      final indexSource = File('web/index.html').readAsStringSync();
      final controllerSource = File(
        'lib/features/classrooms/application/live_classroom_video_effects_controller.dart',
      ).readAsStringSync();

      const defaultBackgroundUrl =
          '/backgrounds/aveli-live-classroom-default.jpg';
      final links = RegExp(
        r'<link\b[^>]*>',
        caseSensitive: false,
      ).allMatches(indexSource).map((match) => match.group(0)!).toList();

      expect(controllerSource, contains("imageUrl: '$defaultBackgroundUrl'"));
      expect(File('web$defaultBackgroundUrl').existsSync(), isTrue);
      expect(
        links.where(
          (link) =>
              link.contains('rel="preload"') &&
              link.contains('href="$defaultBackgroundUrl"'),
        ),
        isEmpty,
      );
      expect(
        indexSource,
        isNot(contains('data-aveli-teacher-presence-default-background="1"')),
      );

      final fontConnections = links.where(
        (link) =>
            link.contains('rel="preconnect"') &&
            link.contains('href="https://fonts.gstatic.com"'),
      );
      expect(fontConnections, hasLength(1));
      expect(fontConnections.single, contains('crossorigin'));

      final mainScriptPreloads = links.where(
        (link) =>
            link.contains('rel="preload"') &&
            link.contains('href="/main.dart.js"'),
      );
      expect(mainScriptPreloads, hasLength(1));
      expect(mainScriptPreloads.single, contains('as="script"'));
      expect(mainScriptPreloads.single, isNot(contains('crossorigin')));
      expect(indexSource, isNot(contains('type="file"')));
      expect(indexSource, isNot(contains('upload')));
    },
  );
}
