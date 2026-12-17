import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/onboarding/data/profile_notice.dart';
import 'package:aveli/features/onboarding/data/onboarding_ui_text.dart';

class ProfileNoticeView extends StatelessWidget {
  const ProfileNoticeView({
    super.key,
    required this.notice,
    required this.onRetry,
    this.text,
  });

  final AsyncValue<ProfileNotice> notice;
  final VoidCallback onRetry;
  final OnboardingUiText? text;

  @override
  Widget build(BuildContext context) => Material(
    color: Colors.white,
    surfaceTintColor: Colors.transparent,
    borderRadius: BorderRadius.circular(16),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: notice.when(
        data: (value) => Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(value.title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            Text(value.body),
            const SizedBox(height: 20),
          ],
        ),
        loading: () => Column(
          children: [
            const Center(child: CircularProgressIndicator()),
            if (text != null) ...[
              const SizedBox(height: 12),
              Text(text!.noticeLoading),
            ],
          ],
        ),
        error: (_, _) => text != null
            ? Column(
                children: [
                  Semantics(liveRegion: true, child: Text(text!.noticeFailed)),
                  const SizedBox(height: 8),
                  TextButton.icon(
                    onPressed: onRetry,
                    icon: const Icon(Icons.refresh),
                    label: Text(text!.retry),
                  ),
                ],
              )
            : Center(
                child: IconButton(
                  tooltip: MaterialLocalizations.of(
                    context,
                  ).refreshIndicatorSemanticLabel,
                  onPressed: onRetry,
                  icon: const Icon(Icons.refresh),
                ),
              ),
      ),
    ),
  );
}
