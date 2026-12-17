import 'package:dio/dio.dart';

const String _networkErrorMessage = 'Nätverksfel. Försök igen.';
const String _unauthorizedErrorMessage = 'Behörighet saknas. Logga in igen.';
const String _notFoundErrorMessage = 'Resursen kunde inte hittas.';
const String _validationErrorMessage =
    'Förfrågan kunde inte behandlas. Kontrollera uppgifterna och försök igen.';
const String _serverErrorMessage =
    'Serverfel. Försök igen senare eller kontakta supporten om problemet kvarstår.';
const String _genericErrorMessage = 'Något gick fel. Försök igen.';

String friendlyHttpError(Object error) {
  if (error is DioException) {
    final status = error.response?.statusCode;
    if (status == null || status == 0) return _networkErrorMessage;
    if (status == 401 || status == 403) return _unauthorizedErrorMessage;
    if (status == 404) return _notFoundErrorMessage;
    if (status >= 400 && status < 500) return _validationErrorMessage;
    if (status >= 500) return _serverErrorMessage;
    return _genericErrorMessage;
  }
  return _genericErrorMessage;
}
