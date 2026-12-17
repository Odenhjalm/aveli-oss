import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class AccountingDownloads extends ConsumerStatefulWidget {
  const AccountingDownloads({super.key});

  @override
  ConsumerState<AccountingDownloads> createState() =>
      _AccountingDownloadsState();
}

class _AccountingDownloadsState extends ConsumerState<AccountingDownloads> {
  static int get latestYear => DateTime.now().year.clamp(2026, 9999);
  int year = latestYear;
  bool busy = false;
  bool synthetic = false;
  String? error;
  Future<Map<String, dynamic>>? options;

  void select(int value) {
    setState(() {
      year = value;
      synthetic = false;
      error = null;
      options = ref
          .read(apiClientProvider)
          .get<Map<String, dynamic>>(
            '/ku90/$year/accounting',
            extra: {kApiHandleForbiddenLocallyExtraKey: true},
          );
    });
  }

  Future<void> save(bool company) async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await ref
          .read(authenticatedDownloadServiceProvider)
          .startDownload(
            '/ku90/$year/accounting.csv?company=$company${synthetic ? "&synthetic=true" : ""}',
            suggestedName:
                'aveli-${synthetic ? "prov-" : ""}${company ? "bolaget" : "min-forsaljning"}-$year.csv',
            isCurrent: () => mounted,
          );
    } catch (_) {
      if (mounted) {
        setState(
          () => error =
              'Filen kunde inte hämtas. Kontrollera din åtkomst och försök igen.',
        );
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ExpansionTile(
      title: const Text('Bokföringsunderlag för bokade sessioner'),
      onExpansionChanged: (open) {
        if (open) select(year);
      },
      children: [
        DropdownButton<int>(
          value: year,
          items: [
            for (var y = latestYear; y >= 2026; y--)
              DropdownMenuItem(value: y, child: Text('År $y')),
          ],
          onChanged: busy
              ? null
              : (value) {
                  if (value != null) select(value);
                },
        ),
        FutureBuilder<Map<String, dynamic>>(
          key: ValueKey(year),
          future: options,
          builder: (context, state) => Column(
            children: [
              if (state.data?['test_available'] == true)
                SwitchListTile(
                  title: const Text('Använd syntetiska provbokningar'),
                  value: synthetic,
                  onChanged: busy
                      ? null
                      : (value) => setState(() => synthetic = value),
                ),
              TextButton.icon(
                icon: const Icon(Icons.download),
                label: const Text('Min försäljning (CSV)'),
                onPressed: busy ? null : () => save(false),
              ),
              if (state.data?['company'] == true)
                TextButton.icon(
                  icon: const Icon(Icons.download),
                  label: const Text('Alla transaktioner (CSV)'),
                  onPressed: busy ? null : () => save(true),
                ),
              if (state.hasError)
                TextButton(
                  onPressed: busy ? null : () => select(year),
                  child: const Text('Kontrollera årsbehörigheten igen'),
                ),
            ],
          ),
        ),
        if (error != null) Text(error!),
      ],
    );
  }
}
