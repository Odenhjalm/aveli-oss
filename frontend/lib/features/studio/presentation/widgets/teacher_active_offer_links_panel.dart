import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:url_launcher/url_launcher_string.dart';

import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_models.dart';

class TeacherActiveOfferLinksPanel extends ConsumerWidget {
  const TeacherActiveOfferLinksPanel({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.listen(teacherSpecialOfferExecutionProvider, (previous, next) {
      final reloaded =
          previous != null &&
          previous.hasValue &&
          previous.isLoading &&
          !next.isLoading;
      if (reloaded) ref.invalidate(teacherActiveOfferLinksProvider);
    });

    return ref
        .watch(teacherActiveOfferLinksProvider)
        .when(
          skipLoadingOnRefresh: false,
          loading: () => const Padding(
            padding: EdgeInsets.only(bottom: 20),
            child: LinearProgressIndicator(minHeight: 2),
          ),
          error: (error, stackTrace) => _CheckFailed(
            onRetry: () => ref.invalidate(teacherActiveOfferLinksProvider),
          ),
          data: (links) {
            if (links.items.isEmpty) return const SizedBox.shrink();
            return _LinkList(
              links: links,
              onRecheck: () => ref.invalidate(teacherActiveOfferLinksProvider),
            );
          },
        );
  }
}

class _CheckFailed extends StatelessWidget {
  const _CheckFailed({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Länkarna kunde inte kontrolleras, så ingen länk visas just nu.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
          TextButton.icon(
            key: const ValueKey<String>('teacher-active-offer-links-retry'),
            onPressed: onRetry,
            icon: const Icon(Icons.refresh),
            label: const Text('Försök igen'),
          ),
        ],
      ),
    );
  }
}

class _LinkList extends StatelessWidget {
  const _LinkList({required this.links, required this.onRecheck});

  final TeacherActiveOfferLinks links;
  final VoidCallback onRecheck;

  String _checkedAtText() {
    final local = links.checkedAt.toLocal();
    String twoDigits(int input) => input.toString().padLeft(2, '0');
    return '${local.year}-${twoDigits(local.month)}-${twoDigits(local.day)} '
        '${twoDigits(local.hour)}:${twoDigits(local.minute)}';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Aktiva erbjudanden',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            'Kontrollerade mot den publika sidan ${_checkedAtText()}.',
            key: const ValueKey<String>('teacher-active-offer-links-checked'),
            style: theme.textTheme.bodySmall,
          ),
          TextButton.icon(
            key: const ValueKey<String>('teacher-active-offer-links-recheck'),
            onPressed: onRecheck,
            icon: const Icon(Icons.refresh),
            label: const Text('Kontrollera igen'),
          ),
          const SizedBox(height: 8),
          for (final item in links.items)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: _LinkRow(item: item),
            ),
        ],
      ),
    );
  }
}

class _LinkRow extends StatelessWidget {
  const _LinkRow({required this.item});

  final TeacherActiveOfferLink item;

  Future<void> _copy(BuildContext context, String url) async {
    var copied = true;
    try {
      await Clipboard.setData(ClipboardData(text: url));
    } catch (_) {
      copied = false;
    }
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          copied
              ? 'Länken är kopierad.'
              : 'Länken kunde inte kopieras. Markera den och kopiera för hand.',
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final url = item.offerUrl;
    final price = item.formattedPrice;
    return DecoratedBox(
      key: ValueKey<String>('teacher-active-offer-link-${item.specialOfferId}'),
      decoration: BoxDecoration(
        border: Border.all(color: theme.colorScheme.outlineVariant),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  url != null ? Icons.verified_outlined : Icons.link_off,
                  size: 20,
                  color: url != null ? null : theme.colorScheme.error,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    item.title,
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                if (price != null) ...[
                  const SizedBox(width: 12),
                  Text(price, style: theme.textTheme.titleSmall),
                ],
              ],
            ),
            const SizedBox(height: 6),
            Text(item.statusText, style: theme.textTheme.bodySmall),
            if (url != null) ...[
              const SizedBox(height: 8),
              SelectableText(url, style: theme.textTheme.bodyMedium),
              const SizedBox(height: 4),
              Wrap(
                spacing: 8,
                children: [
                  TextButton.icon(
                    key: ValueKey<String>(
                      'teacher-active-offer-link-copy-${item.specialOfferId}',
                    ),
                    onPressed: () => _copy(context, url),
                    icon: const Icon(Icons.copy),
                    label: const Text('Kopiera länk'),
                  ),
                  TextButton.icon(
                    key: ValueKey<String>(
                      'teacher-active-offer-link-open-${item.specialOfferId}',
                    ),
                    onPressed: () => launchUrlString(
                      url,
                      mode: LaunchMode.externalApplication,
                    ),
                    icon: const Icon(Icons.open_in_new),
                    label: const Text('Öppna'),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}
