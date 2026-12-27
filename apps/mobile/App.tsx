import { StatusBar } from 'expo-status-bar';
import { StyleSheet, Text, View, TouchableOpacity, Linking, ScrollView } from 'react-native';

export default function App() {
  const openRepo = () => {
    Linking.openURL('https://github.com/RunTimeAdmin/runtime-fence-ai');
  };

  return (
    <ScrollView style={styles.container}>
      <View style={styles.content}>
        <StatusBar style="light" />
        
        {/* Header */}
        <Text style={styles.title}>
          <Text style={styles.killswitch}>Runtime Fence</Text>
        </Text>
        <Text style={styles.subtitle}>Because every AI needs an off switch.</Text>

        {/* Features */}
        <View style={styles.featureCard}>
          <Text style={styles.featureTitle}>Runtime Fence</Text>
          <Text style={styles.featureDesc}>Real-time AI agent monitoring and control</Text>
        </View>
        

        {/* CTA Button */}
        <TouchableOpacity style={styles.button} onPress={openRepo}>
          <Text style={styles.buttonText}>View on GitHub</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#000',
  },
  content: {
    padding: 20,
    paddingTop: 60,
  },
  title: {
    fontSize: 36,
    fontWeight: 'bold',
    textAlign: 'center',
    marginBottom: 8,
  },
  killswitch: {
    color: '#ef4444',
  },
  subtitle: {
    fontSize: 16,
    color: '#9ca3af',
    textAlign: 'center',
    marginBottom: 32,
  },
  featureCard: {
    backgroundColor: '#111',
    borderRadius: 12,
    padding: 16,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: '#333',
  },
  featureTitle: {
    color: '#fff',
    fontSize: 18,
    fontWeight: '600',
  },
  featureDesc: {
    color: '#9ca3af',
    fontSize: 14,
    marginTop: 4,
  },
  button: {
    backgroundColor: '#dc2626',
    borderRadius: 12,
    padding: 16,
    marginTop: 12,
    marginBottom: 24,
  },
  buttonText: {
    color: '#fff',
    fontSize: 16,
    fontWeight: 'bold',
    textAlign: 'center',
  },
});