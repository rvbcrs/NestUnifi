package onvif

import (
	"fmt"
	"net/http"
	"strings"

	"github.com/Aiaid/onvif-proxy/internal/config"
	"github.com/Aiaid/onvif-proxy/internal/soap"
)

// A recorder asks a camera for its microphone here and does not find it in the stream by itself. Every stream with
// sound carries what NestUnifi's ffmpeg makes: AAC, two channels, 48 kHz, 96 kbit/s.

func audioEncoderToken(st *config.Stream) string { return "aec_" + st.Name }

func (s *Server) audioStreams() []*config.Stream {
	var out []*config.Stream
	for _, st := range s.dev.Streams {
		if st.Sound != "" {
			out = append(out, st)
		}
	}
	return out
}

func (s *Server) audioSourceConfig(tag string) string {
	return fmt.Sprintf(`<%s token="asc"><tt:Name>asc</tt:Name><tt:UseCount>%d</tt:UseCount><tt:SourceToken>asrc</tt:SourceToken></%s>`,
		tag, len(s.audioStreams()), tag)
}

func audioEncoderConfig(tag string, st *config.Stream) string {
	token := soap.XMLEscape(audioEncoderToken(st))
	return fmt.Sprintf(`<%s token="%s"><tt:Name>%s</tt:Name><tt:UseCount>1</tt:UseCount>`, tag, token, token) +
		"<tt:Encoding>AAC</tt:Encoding><tt:Bitrate>96</tt:Bitrate><tt:SampleRate>48</tt:SampleRate>" +
		"<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address><tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>" +
		"<tt:SessionTimeout>PT10S</tt:SessionTimeout></" + tag + ">"
}

// handleAudio answers the requests about sound and reports whether this was one. A camera without sound has empty lists.
func (s *Server) handleAudio(w http.ResponseWriter, req *soap.Request) bool {
	streams := s.audioStreams()
	var b strings.Builder
	switch req.Action {
	case "GetAudioSources":
		if len(streams) > 0 {
			b.WriteString(`<trt:AudioSources token="asrc"><tt:Channels>2</tt:Channels></trt:AudioSources>`)
		}
	case "GetAudioSourceConfigurations", "GetCompatibleAudioSourceConfigurations":
		if len(streams) > 0 {
			b.WriteString(s.audioSourceConfig("trt:Configurations"))
		}
	case "GetAudioEncoderConfigurations", "GetCompatibleAudioEncoderConfigurations":
		for _, st := range streams {
			b.WriteString(audioEncoderConfig("trt:Configurations", st))
		}
	case "GetAudioSourceConfiguration":
		if len(streams) == 0 {
			soap.WriteInvalidArg(w, "no such configuration")
			return true
		}
		b.WriteString(s.audioSourceConfig("trt:Configuration"))
	case "GetAudioEncoderConfiguration":
		token, _ := soap.ExtractElement(req.Body, "ConfigurationToken")
		for _, st := range streams {
			if audioEncoderToken(st) == token {
				b.WriteString(audioEncoderConfig("trt:Configuration", st))
			}
		}
		if b.Len() == 0 {
			soap.WriteInvalidArg(w, "no such configuration: "+token)
			return true
		}
	case "GetAudioEncoderConfigurationOptions":
		b.WriteString("<trt:Options>")
		if len(streams) > 0 {
			b.WriteString("<tt:Options><tt:Encoding>AAC</tt:Encoding><tt:BitrateList><tt:Items>96</tt:Items></tt:BitrateList>" +
				"<tt:SampleRateList><tt:Items>48</tt:Items></tt:SampleRateList></tt:Options>")
		}
		b.WriteString("</trt:Options>")
	default:
		return false
	}
	write(w, "<trt:"+req.Action+"Response>"+b.String()+"</trt:"+req.Action+"Response>")
	return true
}
