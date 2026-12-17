import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/features/ku90/accounting_downloads.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends Fake implements ApiClient {
  _Api(this.company);
  final bool company;
  @override
  Future<T> get<T>(
    String path, {
    Map<String, dynamic>? queryParameters,
    T Function(Map<String, dynamic>)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    expect(skipAuth, false);
    return <String, dynamic>{'company': company} as T;
  }
}

class _Downloads implements AuthenticatedDownloadService {
  String? endpoint;
  String? filename;
  @override
  Future<void> startDownload(
    String endpoint, {
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    expect(isCurrent!(), true);
    this.endpoint = endpoint;
    filename = suggestedName;
  }
}

void main() {
  for (final company in [false, true]) {
    testWidgets(
      company
          ? 'Ekonomi kan välja hela bolagets underlag'
          : 'Säljaren erbjuds bara egen försäljning',
      (tester) async {
        final downloads = _Downloads();
        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              apiClientProvider.overrideWithValue(_Api(company)),
              authenticatedDownloadServiceProvider.overrideWithValue(downloads),
            ],
            child: const MaterialApp(
              home: Scaffold(body: AccountingDownloads()),
            ),
          ),
        );
        await tester.tap(find.text('Bokföringsunderlag för bokade sessioner'));
        await tester.pumpAndSettle();
        final all = find.text('Alla transaktioner (CSV)');
        final own = find.text('Min försäljning (CSV)');
        expect(all, company ? findsOneWidget : findsNothing);
        expect(own, findsOneWidget);
        await tester.tap(company ? all : own);
        await tester.pumpAndSettle();
        final year = DateTime.now().year.clamp(2026, 9999);
        expect(
          downloads.endpoint,
          '/ku90/$year/accounting.csv?company=$company',
        );
        expect(
          downloads.filename,
          company
              ? 'aveli-bolaget-$year.csv'
              : 'aveli-min-forsaljning-$year.csv',
        );
      },
    );
  }
}
