import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/utils/iphone_orientation_policy.dart';

void main() {
  final orientationCalls = <List<String>>[];

  setUp(() {
    AveliPhoneOrientationPolicy.resetForTesting();
    orientationCalls.clear();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
          if (call.method == 'SystemChrome.setPreferredOrientations') {
            orientationCalls.add(List<String>.from(call.arguments as List));
          }
          return null;
        });
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null);
    AveliPhoneOrientationPolicy.resetForTesting();
  });

  testWidgets('phone app surfaces stay portrait until video playback opts in', (
    tester,
  ) async {
    await _withIosPlatform(() async {
      await _pumpOrientationSurface(
        tester,
        width: 390,
        child: const Text('portrait page'),
      );

      expect(orientationCalls, [
        ['DeviceOrientation.portraitUp'],
      ]);

      await _pumpOrientationSurface(
        tester,
        width: 390,
        child: const VideoOrientationScope(child: Text('video page')),
      );

      expect(orientationCalls.last, [
        'DeviceOrientation.portraitUp',
        'DeviceOrientation.landscapeLeft',
        'DeviceOrientation.landscapeRight',
      ]);

      await _pumpOrientationSurface(
        tester,
        width: 390,
        child: const Text('portrait page again'),
      );

      expect(orientationCalls.last, ['DeviceOrientation.portraitUp']);

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();

      expect(orientationCalls.last, isEmpty);
    });
  });

  testWidgets('tablet width clears scoped phone orientation policy', (
    tester,
  ) async {
    await _withIosPlatform(() async {
      await _pumpOrientationSurface(
        tester,
        width: 430,
        child: const Text('phone page'),
      );
      expect(orientationCalls.last, ['DeviceOrientation.portraitUp']);

      await _pumpOrientationSurface(
        tester,
        width: 834,
        child: const Text('tablet page'),
      );

      expect(orientationCalls.last, isEmpty);
    });
  });
}

Future<void> _withIosPlatform(Future<void> Function() body) async {
  final previousPlatformOverride = debugDefaultTargetPlatformOverride;
  debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
  try {
    await body();
  } finally {
    debugDefaultTargetPlatformOverride = previousPlatformOverride;
  }
}

Future<void> _pumpOrientationSurface(
  WidgetTester tester, {
  required double width,
  required Widget child,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      home: MediaQuery(
        data: MediaQueryData(size: Size(width, 844)),
        child: AveliPhoneOrientationGate(child: child),
      ),
    ),
  );
  await tester.pump();
}
