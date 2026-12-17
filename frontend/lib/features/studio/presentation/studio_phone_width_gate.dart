import 'package:flutter/material.dart';

import 'package:aveli/shared/widgets/glass_card.dart';

const double studioEditorMinimumLogicalWidth = 430;
const String studioEditorPhoneWidthBlockedMessage =
    'Använd en enhet med större skärm för att använda editorn';
const Key studioLessonEditorPhoneWidthGateKey = ValueKey<String>(
  'lesson_editor_phone_width_gate',
);

bool isStudioEditorPhoneWidth(BuildContext context) {
  final width = MediaQuery.sizeOf(context).width;
  return width.isFinite && width <= studioEditorMinimumLogicalWidth;
}

class StudioLessonEditorWidthGate extends StatelessWidget {
  const StudioLessonEditorWidthGate({
    super.key,
    required this.builder,
    this.minHeight,
  });

  final WidgetBuilder builder;
  final double? minHeight;

  @override
  Widget build(BuildContext context) {
    if (!isStudioEditorPhoneWidth(context)) {
      return builder(context);
    }

    return Semantics(
      key: studioLessonEditorPhoneWidthGateKey,
      container: true,
      liveRegion: true,
      label: studioEditorPhoneWidthBlockedMessage,
      child: SizedBox(
        width: double.infinity,
        height: minHeight,
        child: const Center(
          child: Padding(
            padding: EdgeInsets.all(16),
            child: GlassCard(
              padding: EdgeInsets.all(24),
              child: Text(
                studioEditorPhoneWidthBlockedMessage,
                textAlign: TextAlign.center,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
