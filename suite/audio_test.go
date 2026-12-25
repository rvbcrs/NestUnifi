package onvif

import (
	"strings"
	"testing"

	"github.com/Aiaid/onvif-proxy/internal/config"
)

func TestSoundIsAnnouncedOnlyForStreamsThatCarryIt(t *testing.T) {
	ask := func(s *Server, body string) string {
		t.Helper()
		r := post(t, s, "/onvif/media_service", soapEnv(wsseHeader("admin", "secret"), body))
		assertValidXML(t, r.Body.Bytes())
		return r.Body.String()
	}
	silent, sounding := testServer(t), testServer(t)
	cfg, err := config.Parse([]byte(strings.Replace(testYAML, "bitrate: 4096\n", "bitrate: 4096\n        sound: /ch1/both\n", 1)))
	if err != nil {
		t.Fatal(err)
	}
	sounding.dev.Streams = cfg.Devices[0].Streams

	profiles := ask(sounding, "<trt:GetProfiles/>")
	main, sub, _ := strings.Cut(profiles, `token="profile_sub"`)
	// The schema fixes this order inside a profile.
	at := -1
	for _, node := range []string{"<tt:VideoSourceConfiguration ", "<tt:AudioSourceConfiguration ", "<tt:VideoEncoderConfiguration ", "<tt:AudioEncoderConfiguration "} {
		next := strings.Index(main, node)
		if next <= at {
			t.Fatalf("%s is missing or out of order:\n%s", node, main)
		}
		at = next
	}
	if !strings.Contains(main, "<tt:Encoding>AAC</tt:Encoding>") || strings.Contains(sub, "Audio") {
		t.Fatalf("sound is announced for the wrong stream:\n%s", profiles)
	}
	for body, want := range map[string]string{
		"<trt:GetProfile><trt:ProfileToken>profile_main</trt:ProfileToken></trt:GetProfile>": `<tt:AudioEncoderConfiguration token="aec_main">`,
		"<trt:GetAudioSources/>":                         `<trt:AudioSources token="asrc"><tt:Channels>2</tt:Channels>`,
		"<trt:GetAudioSourceConfigurations/>":            `<trt:Configurations token="asc">`,
		"<trt:GetAudioSourceConfiguration/>":             `<trt:Configuration token="asc">`,
		"<trt:GetCompatibleAudioSourceConfigurations/>":  `<trt:Configurations token="asc">`,
		"<trt:GetAudioEncoderConfigurations/>":           `<trt:Configurations token="aec_main">`,
		"<trt:GetCompatibleAudioEncoderConfigurations/>": `<trt:Configurations token="aec_main">`,
		"<trt:GetAudioEncoderConfiguration><trt:ConfigurationToken>aec_main</trt:ConfigurationToken></trt:GetAudioEncoderConfiguration>": `<trt:Configuration token="aec_main">`,
		"<trt:GetAudioEncoderConfigurationOptions/>": "<tt:SampleRateList><tt:Items>48</tt:Items></tt:SampleRateList>",
	} {
		if got := ask(sounding, body); !strings.Contains(got, want) {
			t.Errorf("%s: missing %s in\n%s", body, want, got)
		}
		if got := ask(silent, body); strings.Contains(got, "token=\"a") || strings.Contains(got, "AAC") {
			t.Errorf("%s: a silent camera announces sound:\n%s", body, got)
		}
	}
	uri := func(s *Server, profile string) string {
		return ask(s, "<trt:GetStreamUri><trt:ProfileToken>"+profile+"</trt:ProfileToken></trt:GetStreamUri>")
	}
	if got := uri(sounding, "profile_main"); !strings.Contains(got, ":8551/ch1/both<") {
		t.Errorf("a recorder does not get the path with sound:\n%s", got)
	}
	if got := uri(sounding, "profile_sub"); !strings.Contains(got, ":8551/ch1/sub<") {
		t.Errorf("a stream without sound changed its path:\n%s", got)
	}
	unknown := "<trt:GetAudioEncoderConfiguration><trt:ConfigurationToken>aec_sub</trt:ConfigurationToken></trt:GetAudioEncoderConfiguration>"
	if got := ask(sounding, unknown); !strings.Contains(got, "Fault") {
		t.Errorf("a stream without sound has an audio encoder:\n%s", got)
	}
}
