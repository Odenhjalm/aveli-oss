import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class ReporterView extends ConsumerStatefulWidget {
  const ReporterView({super.key, required this.year, required this.seller});

  final int year;
  final String seller;

  @override
  ConsumerState<ReporterView> createState() => _ReporterViewState();
}

class _ReporterViewState extends ConsumerState<ReporterView> {
  Map<String, dynamic>? values;
  String? message;
  bool reading = false;

  Future<void> read() async {
    setState(() {
      reading = true;
      message = null;
      values = null;
    });
    try {
      final report = await ref
          .read(apiClientProvider)
          .get<Map<String, dynamic>>(
            '/ku90/${widget.year}/reporter/${widget.seller}',
            extra: {kApiHandleForbiddenLocallyExtraKey: true},
          );
      if (mounted) {
        setState(() => values = report['values'] as Map<String, dynamic>);
      }
    } on DioException catch (error) {
      if (mounted) {
        setState(
          () => message = error.response?.statusCode == 403
              ? 'Du saknar rapportörsuppdrag för det här året.'
              : 'Uppgifterna kunde inte hämtas.',
        );
      }
    } finally {
      if (mounted) setState(() => reading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!ref.watch(authSessionScopeProvider).isAuthenticated) {
      return const SizedBox.shrink();
    }
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'KU90 · ${widget.year}',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            TextButton(
              onPressed: reading ? null : read,
              child: Text(reading ? 'Hämtar…' : 'Läs säljaruppgifter'),
            ),
            if (message != null) Text(message!),
            for (final field
                in values?.entries ?? const <MapEntry<String, dynamic>>[])
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(
                  field.key == 'OrgNamn' ? 'Företagsnamn' : field.key,
                ),
                subtitle: Text(field.value.toString()),
              ),
          ],
        ),
      ),
    );
  }
}
