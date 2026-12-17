import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';

String studioCommandFailure(Object error, SurfaceTextBundle text) {
  if (error is StudioPublicationRefused) {
    return error.details.map((item) => item.message).join('\n');
  }
  if (error is StudioAssessmentRefusal) return error.message;
  return text.text(StudioAssessmentTextIds.saveFailed);
}

class StudioAsyncState extends ConsumerWidget {
  const StudioAsyncState({
    super.key,
    required this.loading,
    required this.onRetry,
    this.text,
    this.error,
    this.retryRefusals = false,
  });

  final bool loading;
  final VoidCallback onRetry;
  final SurfaceTextBundle? text;
  final Object? error;
  final bool retryRefusals;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final bundle =
        text ?? ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    if (error case final StudioAssessmentRefusal refusal) {
      return Material(
        color: Colors.white,
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: !retryRefusals
              ? Text(refusal.message)
              : Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(refusal.message),
                    if (retryRefusals && !loading) ...[
                      const SizedBox(height: 12),
                      if (bundle?.textOrNull(StudioAssessmentTextIds.retry)
                          case final label?)
                        FilledButton(
                          style: assessmentFilledButtonStyle(),
                          onPressed: onRetry,
                          child: Text(label),
                        )
                      else
                        IconButton(
                          key: const ValueKey<String>(
                            'assessment-neutral-retry',
                          ),
                          onPressed: onRetry,
                          icon: const Icon(Icons.refresh),
                        ),
                    ],
                  ],
                ),
        ),
      );
    }
    return AssessmentAsyncView(
      text: bundle,
      loading: loading,
      textId: loading
          ? StudioAssessmentTextIds.loading
          : StudioAssessmentTextIds.loadFailed,
      retryTextId: StudioAssessmentTextIds.retry,
      onRetry: loading ? null : onRetry,
    );
  }
}

Future<bool> studioConfirm(
  BuildContext context, {
  required String message,
  required String confirmLabel,
  required String cancelLabel,
  required String keyPrefix,
}) async {
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      key: ValueKey<String>('$keyPrefix-confirm'),
      content: Text(message),
      actions: [
        TextButton(
          key: ValueKey<String>('$keyPrefix-confirm-cancel'),
          onPressed: () => Navigator.pop(dialogContext, false),
          child: Text(cancelLabel),
        ),
        FilledButton(
          style: assessmentFilledButtonStyle(),
          key: ValueKey<String>('$keyPrefix-confirm-accept'),
          onPressed: () => Navigator.pop(dialogContext, true),
          child: Text(confirmLabel),
        ),
      ],
    ),
  );
  return confirmed ?? false;
}
