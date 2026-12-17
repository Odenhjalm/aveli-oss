import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/company_session_calendar.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

void main() {
  final location = Uri.tryParse(Uri.base.fragment);
  runApp(
    ProviderScope(
      overrides: [
        teacherSessionRepositoryProvider.overrideWithValue(
          TeacherSessionRepository(Dio(BaseOptions(baseUrl: Uri.base.origin))),
        ),
      ],
      child: MaterialApp(
        locale: const Locale('sv'),
        supportedLocales: const [Locale('sv')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: Scaffold(
          appBar: AppBar(title: const Text('Bokningar')),
          body: location?.path == '/booking'
              ? CompanySessionCalendar(
                  orderId: location?.queryParameters['order'],
                )
              : const Text('Öppna din bokning från testsidan.'),
        ),
      ),
    ),
  );
}
