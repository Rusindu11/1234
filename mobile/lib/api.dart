import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';
import 'package:crypto/crypto.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

String requestKey() {
  final random = Random.secure();
  return base64UrlEncode(List.generate(24, (_) => random.nextInt(256)));
}

String validatedOrigin(String value) {
  final uri = Uri.tryParse(value.trim());
  if (uri == null ||
      uri.scheme != 'https' ||
      uri.host.isEmpty ||
      uri.userInfo.isNotEmpty ||
      (uri.path.isNotEmpty && uri.path != '/') ||
      uri.hasQuery ||
      uri.hasFragment) {
    throw const FormatException(
      'Enter an HTTPS origin without a path, e.g. https://ai.example.com',
    );
  }
  return uri.origin;
}

class ApiError implements Exception {
  final int status;
  final String message;
  ApiError(this.status, this.message);
  @override
  String toString() => message;
}

class Api {
  final storage = const FlutterSecureStorage(
    aOptions: AndroidOptions(encryptedSharedPreferences: true),
  );
  String origin = '', token = '';
  Future<void> init() async {
    origin =
        await storage.read(key: 'origin') ??
        const String.fromEnvironment('RS_API_ORIGIN');
    if (origin.isNotEmpty) origin = validatedOrigin(origin);
    token = await storage.read(key: 'session') ?? '';
  }

  Future<void> connect(String value) async {
    final next = validatedOrigin(value);
    // Never send a previous deployment's access token to another host.
    if (next != origin) {
      await session('');
      origin = next;
      await storage.write(key: 'origin', value: origin);
    }
  }

  Future<void> session(String value) async {
    token = value;
    if (value.isEmpty) {
      await storage.delete(key: 'session');
    } else {
      await storage.write(key: 'session', value: value);
    }
  }

  Map<String, String> get headers => {
    'X-RS-Client': 'android',
    if (token.isNotEmpty) 'Authorization': 'Bearer $token',
  };
  Uri url(String path) {
    if (origin.isEmpty)
      throw ApiError(0, 'Connect to your RS AI server in Settings first.');
    return Uri.parse('$origin/api$path');
  }

  dynamic decode(http.Response r) {
    dynamic data;
    try {
      data = jsonDecode(utf8.decode(r.bodyBytes));
    } on FormatException {
      throw ApiError(
        r.statusCode,
        'The server did not return an API response. Check the address.',
      );
    }
    if (r.statusCode >= 400)
      throw ApiError(
        r.statusCode,
        data is Map && data['detail'] is String
            ? data['detail']
            : 'Request failed (${r.statusCode}). Check your input.',
      );
    return data;
  }

  Future<dynamic> get(String path) async => decode(
    await http
        .get(url(path), headers: headers)
        .timeout(const Duration(seconds: 20)),
  );
  Future<dynamic> post(
    String path,
    Map<String, dynamic> body, {
    String? key,
  }) async => decode(
    await http
        .post(
          url(path),
          headers: {
            ...headers,
            'Content-Type': 'application/json',
            if (key != null) 'Idempotency-Key': key,
          },
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 35)),
  );
  // Reuse the same idempotency key after a timeout, even across an app restart.
  Future<dynamic> operation(String path, Map<String, dynamic> body) async {
    final slot = 'pending:$path';
    final fingerprint = sha256
        .convert(utf8.encode('$origin:$token:${jsonEncode(body)}'))
        .toString();
    final stored = await storage.read(key: slot);
    final old = stored == null ? null : jsonDecode(stored);
    final key = old != null && old['fingerprint'] == fingerprint
        ? old['key'] as String
        : requestKey();
    await storage.write(
      key: slot,
      value: jsonEncode({'fingerprint': fingerprint, 'key': key}),
    );
    final result = await post(path, body, key: key);
    await storage.delete(key: slot);
    return result;
  }

  Future<dynamic> upload(String name, Uint8List bytes) async {
    if (bytes.length > 8 * 1024 * 1024)
      throw ApiError(413, 'Files must be 8 MB or smaller.');
    final req = http.MultipartRequest('POST', url('/files'))
      ..headers.addAll(headers)
      ..files.add(http.MultipartFile.fromBytes('file', bytes, filename: name));
    return decode(
      await http.Response.fromStream(
        await req.send().timeout(const Duration(seconds: 45)),
      ),
    );
  }

  Future<Uint8List> artifact(String id) async {
    final r = await http
        .get(url('/files/$id'), headers: headers)
        .timeout(const Duration(seconds: 45));
    if (r.statusCode != 200) decode(r);
    return r.bodyBytes;
  }
}
