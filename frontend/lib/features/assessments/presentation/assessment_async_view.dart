import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

class AssessmentAsyncView extends StatelessWidget {
  const AssessmentAsyncView({
    super.key,
    this.text,
    required this.textId,
    this.loading = false,
    this.onRetry,
    this.retryTextId = 'assessment.learner.retry',
  }) : _coursePage = false,
       _message = null,
       _retryLabel = null;

  const AssessmentAsyncView.course({
    super.key,
    required String? message,
    String? retryLabel,
    this.onRetry,
  }) : text = null,
       textId = '',
       loading = false,
       retryTextId = '',
       _coursePage = true,
       _message = message,
       _retryLabel = retryLabel;

  final SurfaceTextBundle? text;
  final String textId;
  final bool loading;
  final VoidCallback? onRetry;
  final String retryTextId;
  final bool _coursePage;
  final String? _message;
  final String? _retryLabel;

  @override
  Widget build(BuildContext context) {
    if (_coursePage) {
      final message = _message;
      if (message == null || message.trim().isEmpty) {
        return const SizedBox.shrink();
      }
      final retryLabel = _retryLabel;
      return GlassCard(
        key: const ValueKey<String>('course-assessment-recovery'),
        padding: const EdgeInsets.all(12),
        opacity: 0.16,
        borderRadius: BorderRadius.circular(22),
        borderColor: Colors.white.withValues(alpha: 0.16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(message, style: Theme.of(context).textTheme.bodyMedium),
            if (onRetry != null &&
                retryLabel != null &&
                retryLabel.trim().isNotEmpty)
              TextButton(onPressed: onRetry, child: Text(retryLabel)),
          ],
        ),
      );
    }
    final message = text?.textOrNull(textId);
    final retry = text?.textOrNull(retryTextId);
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(16),
      child: Center(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (loading)
                const CircularProgressIndicator()
              else
                const Icon(Icons.cloud_off_outlined),
              if (message != null) ...[
                const SizedBox(height: 12),
                Text(message, textAlign: TextAlign.center),
              ],
              if (!loading && onRetry != null) ...[
                const SizedBox(height: 12),
                if (retry != null)
                  FilledButton(
                    style: assessmentFilledButtonStyle(),
                    onPressed: onRetry,
                    child: Text(retry),
                  )
                else
                  IconButton(
                    key: const ValueKey<String>('assessment-neutral-retry'),
                    onPressed: onRetry,
                    icon: const Icon(Icons.refresh),
                  ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
