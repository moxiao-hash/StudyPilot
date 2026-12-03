package com.moxiao.studypilot.aimodel;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocketFactory;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.Proxy;
import java.net.Socket;
import java.net.URI;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

@Component
public class ProviderModelsClient {
    private static final int MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
    private final ObjectMapper mapper;
    private final SSLSocketFactory sockets = new PublicTlsSockets();

    public ProviderModelsClient(ObjectMapper mapper) {
        this.mapper = mapper;
    }

    public List<String> fetch(String baseUrl, String key) {
        HttpsURLConnection connection = null;
        try {
            URI uri = URI.create(baseUrl + "/models");
            for (InetAddress address : InetAddress.getAllByName(uri.getHost())) {
                PublicTlsSockets.requirePublic(address);
            }
            connection = (HttpsURLConnection) uri.toURL().openConnection(Proxy.NO_PROXY);
            connection.setSSLSocketFactory(sockets);
            connection.setConnectTimeout(4000);
            connection.setReadTimeout(5000);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Accept", "application/json");
            if (key != null) {
                connection.setRequestProperty("Authorization", "Bearer " + key);
            }
            if (connection.getResponseCode() != 200) {
                throw unavailable();
            }
            try (var body = connection.getInputStream()) {
                byte[] json = body.readNBytes(MAX_RESPONSE_BYTES + 1);
                if (json.length > MAX_RESPONSE_BYTES) {
                    throw unavailable();
                }
                JsonNode data = mapper.readTree(json).path("data");
                if (!data.isArray()) {
                    throw unavailable();
                }
                Set<String> ids = new LinkedHashSet<>();
                for (JsonNode entry : data) {
                    JsonNode id = entry.path("id");
                    if (id.isTextual() && !id.asText().isBlank() && id.asText().length() <= 160) {
                        ids.add(id.asText());
                    }
                }
                return List.copyOf(ids);
            }
        } catch (IOException | tools.jackson.core.JacksonException exception) {
            throw unavailable();
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private static ResponseStatusException unavailable() {
        return new ResponseStatusException(HttpStatus.BAD_GATEWAY, "无法读取模型提供商列表");
    }

    private static final class PublicTlsSockets extends SSLSocketFactory {
        private final SSLSocketFactory delegate = (SSLSocketFactory) SSLSocketFactory.getDefault();

        @Override
        public Socket createSocket(Socket socket, String host, int port, boolean close) throws IOException {
            // Validate the connected peer before TLS and before sending the API key.
            requirePublic(socket.getInetAddress());
            return delegate.createSocket(socket, host, port, close);
        }

        @Override
        public Socket createSocket(String host, int port) throws IOException { throw unsupported(); }
        @Override
        public Socket createSocket(String host, int port, InetAddress local, int localPort) throws IOException { throw unsupported(); }
        @Override
        public Socket createSocket(InetAddress host, int port) throws IOException { throw unsupported(); }
        @Override
        public Socket createSocket(InetAddress host, int port, InetAddress local, int localPort) throws IOException { throw unsupported(); }
        @Override
        public String[] getDefaultCipherSuites() { return delegate.getDefaultCipherSuites(); }
        @Override
        public String[] getSupportedCipherSuites() { return delegate.getSupportedCipherSuites(); }

        private static IOException unsupported() {
            return new IOException("HTTPS connections must verify the connected peer");
        }

        private static void requirePublic(InetAddress address) {
            byte[] ip = address.getAddress();
            int first = Byte.toUnsignedInt(ip[0]);
            int second = Byte.toUnsignedInt(ip[1]);
            int third = Byte.toUnsignedInt(ip[2]);
            boolean publicAddress;
            if (address instanceof Inet4Address) {
                publicAddress = first > 0 && first < 224 && first != 10 && first != 127
                        && !(first == 100 && second >= 64 && second <= 127)
                        && !(first == 169 && second == 254)
                        && !(first == 172 && second >= 16 && second <= 31)
                        && !(first == 192 && (second == 168 || (second == 0 && (third == 0 || third == 2))
                                || (second == 88 && third == 99)))
                        && !(first == 198 && (second == 18 || second == 19 || (second == 51 && third == 100)))
                        && !(first == 203 && second == 0 && third == 113);
            } else {
                publicAddress = (first & 0xe0) == 0x20 && !(first == 0x20 && second == 2)
                        && !(first == 0x20 && second == 1 && (third < 2 || (third == 0x0d && ip[3] == (byte) 0xb8)))
                        && !(first == 0x3f && second == 0xff);
            }
            if (!publicAddress) {
                throw new IllegalArgumentException("模型列表仅能从公网 HTTPS 地址获取");
            }
        }
    }
}
