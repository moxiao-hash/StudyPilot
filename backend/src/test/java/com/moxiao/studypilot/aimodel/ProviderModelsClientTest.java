package com.moxiao.studypilot.aimodel;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.ObjectMapper;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocketFactory;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class ProviderModelsClientTest {
    private final List<String> requested = new ArrayList<>();

    @Test
    void triesVersionedEndpointFirstAndSortsUniqueModelIds() throws Exception {
        HttpsURLConnection ok = success();
        ProviderModelsClient client = client(ok);
        assertThat(client.fetch("https://provider.example", null))
                .isEqualTo(new ProviderModelsClient.Discovery("https://provider.example/v1", List.of("a", "z")));
        assertThat(requested).containsExactly("https://provider.example/v1/models");
        verify(ok).setRequestProperty("User-Agent", "StudyPilot/1.0");
        verify(ok).setRequestProperty("Accept", "application/json");
        verify(ok).setConnectTimeout(8000);
        verify(ok).setReadTimeout(15000);
    }

    @Test
    void fallsBackToUnversionedEndpointAndReturnsItsBaseUrl() throws Exception {
        ProviderModelsClient client = client(connection(404), success());
        assertThat(client.fetch("https://provider.example", null))
                .isEqualTo(new ProviderModelsClient.Discovery("https://provider.example", List.of("a", "z")));
        assertThat(requested).containsExactly("https://provider.example/v1/models", "https://provider.example/models");
    }

    @ParameterizedTest
    @ValueSource(ints = {401, 403})
    void reportsUpstreamAuthenticationError(int status) throws Exception {
        assertThatThrownBy(() -> client(connection(status)).fetch("https://provider.example/v1", null))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessage("API Key 鉴权失败（HTTP " + status + "），请核对 Key 是否正确");
        assertThat(requested).containsExactly("https://provider.example/v1/models");
    }

    @Test
    void reportsMissingEndpointAfterBothPathsReturn404() throws Exception {
        assertThatThrownBy(() -> client(connection(404), connection(404)).fetch("https://provider.example", null))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessage("未找到模型列表接口（HTTP 404），请确认请求链接是否正确（例如末尾是否需要 /v1）");
        assertThat(requested).containsExactly("https://provider.example/v1/models", "https://provider.example/models");
    }

    @Test
    void reportsIoFailureAndOtherUpstreamStatusesAsConnectionErrors() throws Exception {
        HttpsURLConnection unavailable = mock(HttpsURLConnection.class);
        when(unavailable.getResponseCode()).thenThrow(new IOException("connection closed"));
        ProviderModelsClient client = client(unavailable, connection(500));
        for (int call = 0; call < 2; call++) {
            assertThatThrownBy(() -> client.fetch("https://provider.example/v1", null))
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessage("无法获取远端模型列表，请检查请求链接和网络");
        }
    }

    @Test
    void socketOverloadsConnectByValidatedAddressThenDelegateTls() throws Exception {
        InetAddress address = InetAddress.getByName("8.8.8.8");
        Socket plain = mock(Socket.class);
        Socket tls = mock(Socket.class);
        SSLSocketFactory delegate = mock(SSLSocketFactory.class);
        when(delegate.createSocket(plain, "8.8.8.8", 443, true)).thenReturn(tls);
        var factory = new ProviderModelsClient.PublicTlsSockets(delegate, () -> plain);

        assertThat(factory.createSocket("8.8.8.8", 443)).isSameAs(tls);
        assertThat(factory.createSocket(address, 443)).isSameAs(tls);
        var calls = inOrder(plain, delegate);
        for (int call = 0; call < 2; call++) {
            calls.verify(plain).connect(new InetSocketAddress(address, 443), 8000);
            calls.verify(delegate).createSocket(plain, "8.8.8.8", 443, true);
        }
    }

    private ProviderModelsClient client(HttpsURLConnection... connections) {
        return new ProviderModelsClient(new ObjectMapper()) {
            @Override
            HttpsURLConnection openConnection(URI uri) {
                int index = requested.size();
                requested.add(uri.toString());
                return connections[index];
            }
        };
    }

    private static HttpsURLConnection success() throws IOException {
        HttpsURLConnection connection = connection(200);
        when(connection.getInputStream()).thenReturn(new ByteArrayInputStream(
                """
                {"data":[{"id":"z"},{"id":"a"},{"id":"z"}]}
                """.getBytes(StandardCharsets.UTF_8)));
        return connection;
    }

    private static HttpsURLConnection connection(int status) throws IOException {
        HttpsURLConnection connection = mock(HttpsURLConnection.class);
        when(connection.getResponseCode()).thenReturn(status);
        return connection;
    }
}
