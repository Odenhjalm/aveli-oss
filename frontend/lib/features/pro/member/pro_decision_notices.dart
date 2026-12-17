import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/notifications_repository.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

final proDecisionNoticesProvider =
    FutureProvider.autoDispose<List<ProDecisionNotice>>(
      (ref) => ref.watch(notificationsRepositoryProvider).proDecisions(),
    );

class ProDecisionNotices extends ConsumerStatefulWidget {
  const ProDecisionNotices({super.key});

  @override
  ConsumerState<ProDecisionNotices> createState() => _ProDecisionNoticesState();
}

class _ProDecisionNoticesState extends ConsumerState<ProDecisionNotices> {
  final _reading = <String>{};

  Future<void> _read(ProDecisionNotice notice) async {
    setState(() => _reading.add(notice.id));
    try {
      await ref.read(notificationsRepositoryProvider).markRead(notice.id);
      ref.invalidate(proDecisionNoticesProvider);
    } catch (_) {
    } finally {
      if (mounted) setState(() => _reading.remove(notice.id));
    }
  }

  @override
  Widget build(BuildContext context) {
    final notices =
        ref.watch(proDecisionNoticesProvider).asData?.value ??
        const <ProDecisionNotice>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final notice in notices)
          Card(
            key: Key('pro-decision-${notice.id}'),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    notice.title,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  Text(notice.body),
                  const SizedBox(height: 8),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      key: Key('pro-decision-read-${notice.id}'),
                      onPressed: _reading.contains(notice.id)
                          ? null
                          : () => _read(notice),
                      child: Text(notice.readLabel),
                    ),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}
