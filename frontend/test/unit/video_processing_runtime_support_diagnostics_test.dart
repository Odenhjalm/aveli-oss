import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_blur_runtime_support.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_runtime_support.dart';

void main() {
  group('Video processing runtime support diagnostics', () {
    test('reports blur bridge readiness without activating processors', () {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];

      final support = backgroundBlurRuntimeSupport(
        diagnosticsSink: diagnostics.add,
      );

      expect(support.available, false);
      expect(diagnostics, hasLength(1));
      expect(
        diagnostics.single.eventName,
        'teacher_presence_web_bridge_readiness_checked',
      );
      expect(diagnostics.single.boundary, 'js_bridge_readiness');
      expect(
        diagnostics.single.toData(),
        containsPair('processor_mode', 'blur'),
      );
      expect(diagnostics.single.toData(), contains('duration_ms'));
    });

    test('reports image bridge readiness without activating processors', () {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];

      final support = backgroundImageReplacementRuntimeSupport(
        diagnosticsSink: diagnostics.add,
      );

      expect(support.available, false);
      expect(diagnostics, hasLength(1));
      expect(
        diagnostics.single.eventName,
        'teacher_presence_web_bridge_readiness_checked',
      );
      expect(diagnostics.single.boundary, 'js_bridge_readiness');
      expect(
        diagnostics.single.toData(),
        containsPair('processor_mode', 'image'),
      );
      expect(diagnostics.single.toData(), contains('duration_ms'));
    });
  });
}
