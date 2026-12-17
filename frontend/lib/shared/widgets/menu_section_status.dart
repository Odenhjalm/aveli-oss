import 'package:flutter/material.dart';

import 'package:aveli/shared/theme/design_tokens.dart';

class MenuSectionHeading extends StatelessWidget {
  const MenuSectionHeading(this.title, {super.key, this.subtitle});

  final String title;
  final String? subtitle;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: 12, bottom: 16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Semantics(
            header: true,
            child: Text(
              title,
              style: theme.textTheme.headlineSmall?.copyWith(
                color: DesignTokens.bodyTextColor,
                fontWeight: FontWeight.w800,
              ),
            ),
          ),
          if (subtitle case final text?) ...[
            const SizedBox(height: 4),
            Text(
              text,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: DesignTokens.bodyTextColor.withValues(alpha: 0.78),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class MenuSectionStatus extends StatelessWidget {
  const MenuSectionStatus({
    super.key,
    required this.title,
    this.message,
    this.onRetry,
  });

  final String title;
  final String? message;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        MenuSectionHeading(title),
        if (message case final text?)
          Semantics(liveRegion: true, child: Text(text))
        else
          CircularProgressIndicator(semanticsLabel: 'Laddar $title'),
        if (onRetry != null)
          TextButton(onPressed: onRetry, child: const Text('Försök igen')),
        const SizedBox(height: 24),
      ],
    );
  }
}
