import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'package:aveli/features/practice/quality/quality_repository.dart';
import 'package:aveli/features/studio/data/studio_practice.dart'
    show StudioPracticeOutcome;

class FailedPracticeSession {
  FailedPracticeSession(Object? raw) {
    final data = practiceMap(raw);
    booking = practiceString(data['booking_ref']);
    student = practiceNullableString(data['student_display_name']);
    recipient = practiceNullableString(data['recipient_display_name']);
    schedule = practiceString(data['schedule_display']);
    outcome = StudioPracticeOutcome(data['session_outcome']);
    if (!outcome.failed) throw StateError('Not a failed session');
  }
  late final String booking, schedule;
  late final String? student, recipient;
  late final StudioPracticeOutcome outcome;
}

class FailedPracticeSessions {
  FailedPracticeSessions(Object? raw) {
    final data = practiceMap(practiceMap(raw)['data']);
    title = practicePresentation(data['presentation']).text('body');
    items = List.unmodifiable(
      practiceList(data['items']).map(FailedPracticeSession.new),
    );
  }
  late final String title;
  late final List<FailedPracticeSession> items;
}

class PracticeFailedSessionsSection extends ConsumerStatefulWidget {
  const PracticeFailedSessionsSection({super.key});

  @override
  ConsumerState<PracticeFailedSessionsSection> createState() =>
      _PracticeFailedSessionsSectionState();
}

class _PracticeFailedSessionsSectionState
    extends ConsumerState<PracticeFailedSessionsSection> {
  FailedPracticeSessions? _read;
  final _cancel = CancelToken();

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void dispose() {
    _cancel.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final client = ref.read(practiceQualityRepositoryProvider).client;
      final raw = await practiceGet(
        client,
        ApiPaths.operatorPracticeFailedSessions,
        cancelToken: _cancel,
      );
      final read = FailedPracticeSessions(raw);
      if (mounted) setState(() => _read = read);
    } catch (_) {
    }
  }

  @override
  Widget build(BuildContext context) {
    final read = _read;
    if (read == null || read.items.isEmpty) return const SizedBox.shrink();
    final theme = Theme.of(context);
    return Column(
      key: const ValueKey('practice-failed-sessions'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Divider(height: 32),
        Text(read.title, style: theme.textTheme.titleMedium),
        for (final item in read.items)
          ListTile(
            key: ValueKey('practice-failed-${item.booking}'),
            contentPadding: EdgeInsets.zero,
            leading: Icon(
              Icons.report_outlined,
              color: theme.colorScheme.error,
            ),
            title: Text(
              [item.student, item.recipient].whereType<String>().join(' → '),
            ),
            subtitle: Text(
              [
                item.schedule,
                ...item.outcome.reasons,
                if (item.outcome.counting case final counting?) counting,
              ].join('\n'),
            ),
          ),
      ],
    );
  }
}
